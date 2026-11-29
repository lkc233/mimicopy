#!/usr/bin/env python3
"""Lyrics of a (Japanese) vocal stem with one timestamp per mora.

  .venv-align/bin/python tools/lyric_align.py <vocal.wav> <out.json> --lyrics lyrics.lrc [--readings r.txt]
  .venv-align/bin/python tools/lyric_align.py <vocal.wav> <out.json> [--asr whisper|qwen]
        [--primary ctc|qwen] [--device cuda:0]

Steps
  1. cut the stem into phrases at silences (RMS gate), each <= --max-seg seconds
  2. ASR per phrase: Qwen3-ASR-1.7B (Apache-2.0) or Whisper large-v3 (MIT)
  With --lyrics (downloaded text, see tools/fetch_lyrics.py; the preferred way) steps 1-2 are skipped:
     .lrc ("[mm:ss.xx] line"): every line is CTC-aligned inside its own window
          [its time - --pre, next line's time + --post], not before the previous line's last mora;
          a line whose window holds almost no sound in the stem is skipped (backing-only lines
          when the stem is the lead vocal) and listed with "skipped": true
     .txt (no times): the whole text is aligned in one pass over the whole stem
     Text in brackets （…） is backing vocals and dropped unless --keep-parens; --only-parens aligns only that text
     (run it on the backing vocal stem: notes/backing_lyrics_align.json).
     --readings: file with lines "surface=kana" for song-specific readings (e.g. 宇宙=そら)
  3. text -> kana readings (MeCab + UniDic via fugashi, one space-separated phrase at a time)
     -> morae (small kana attach to the previous kana; っ / ん / ー are morae of their own, flagged
     "special"; a small vowel that only lengthens the previous kana, as in ねぇ, becomes ー;
     Latin interjections such as "Ah" are read from a small table, other Latin words are dropped)
  4. two independent aligners, both fed the mora sequence of each phrase:
       ctc  : vumichien/wav2vec2-large-xlsr-japanese-hiragana (Apache-2.0), CTC forced alignment
              with torchaudio, 20 ms frames
       qwen : Qwen3-ForcedAligner-0.6B (Apache-2.0), 80 ms steps
  Output JSON: {"segments":[{start,end,text (,lrc,score,skipped with --lyrics)}], "morae":[{text, kana, romaji, start, end,
     special, seg, start_ctc, end_ctc, score_ctc, start_qwen, end_qwen}]}
     text  = the written word the mora belongs to (kanji etc.), kana = the mora itself
     start/end = the --primary aligner's times; with ctc, "end" is the next mora's start in the
     same phrase (CTC spikes are short), capped at 1 s; end_ctc is the raw span end.
     score_ctc = mean posterior of the mora's kana over its frames (low = unreliable).
"""
import argparse, json, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

import numpy as np

SR = 16000
SMALL = set("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")
SPECIAL = set("っんーッン")
KANA_RE = re.compile(r"[ぁ-ゖァ-ヺー]")
VOWEL = {v: set(ks) for v, ks in {"ぁ": "あかがさざただなはばぱまやらわゃ", "ぃ": "いきぎしじちぢにひびぴみり",
         "ぅ": "うくぐすずつづぬふぶぷむゆるゅ", "ぇ": "えけげせぜてでねへべぺめれ", "ぉ": "おこごそぞとどのほぼぽもよろをょ"}.items()}
LATIN = {"ah": "あ", "aah": "あー", "oh": "お", "ooh": "うー", "uh": "う", "la": "ら", "na": "な", "wow": "わお",
         "hey": "へい", "yeah": "いぇい", "woo": "うー", "wo": "うぉ", "ha": "は"}


def kata2hira(s):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)


def segments_by_energy(y, max_seg=20.0, min_gap=0.35, pad=0.15, db=-38.0):
    """Voiced-energy regions (s, e) in seconds. Gate is relative to the 95th percentile RMS."""
    hop = 320
    n = len(y) // hop
    rms = np.sqrt((y[: n * hop].reshape(n, hop) ** 2).mean(1) + 1e-12)
    ref = np.percentile(rms, 95)
    on = 20 * np.log10(rms / ref + 1e-9) > db
    t = hop / SR
    regs, i = [], 0
    while i < n:
        if on[i]:
            j = i
            while j < n and on[j]: j += 1
            regs.append([i * t, j * t]); i = j
        else: i += 1
    merged = []
    for r in regs:
        if merged and r[0] - merged[-1][1] < min_gap: merged[-1][1] = r[1]
        else: merged.append(r)
    merged = [r for r in merged if r[1] - r[0] > 0.12]
    # split long regions at their quietest point, recursively
    out = []
    def split(s, e):
        if e - s <= max_seg: out.append((s, e)); return
        a, b = int((s + 2.0) / t), int((e - 2.0) / t)
        k = a + int(np.argmin(np.convolve(rms[a:b], np.ones(10) / 10, "same")))
        split(s, k * t); split(k * t, e)
    for s, e in merged: split(s, e)
    dur = len(y) / SR
    return [(max(0.0, s - pad), min(dur, e + pad)) for s, e in out]


def group_phrases(regs, max_seg=20.0, join_gap=1.0):
    """Join neighbouring energy regions into phrases for ASR (speech models like context)."""
    ph = []
    for s, e in regs:
        if ph and s - ph[-1][1] < join_gap and e - ph[-1][0] <= max_seg: ph[-1][1] = e
        else: ph.append([s, e])
    return [tuple(p) for p in ph]


_ROM = None
def romaji(m):
    global _ROM
    if _ROM is None:
        import pykakasi
        _ROM = pykakasi.kakasi()
    if m == "っ": return "(q)"
    if m == "ー": return "(-)"
    return "".join(x["hepburn"] for x in _ROM.convert(m)) or m


_TAGGER = None
def to_morae(text, readings=None):
    """[(word_surface, mora_kana, romaji, special)] for a Japanese string.
    Readings come from MeCab + UniDic (fugashi, unidic-lite), phrase by phrase (split at spaces:
    the tagger misreads across lyric phrase breaks, e.g. "僕の声 君の声の" -> くん);
    readings = {surface: kana} overrides the dictionary. Latin words not in LATIN and symbols are dropped."""
    global _TAGGER
    if _TAGGER is None:
        import fugashi
        _TAGGER = fugashi.Tagger()
    out = []
    for k, v in (readings or {}).items(): text = text.replace(k, f" \0{v}\0{k}\0 ")
    for phrase in text.split():
        if phrase.startswith("\0"):           # reading override: \0kana\0surface\0
            words = [(phrase.split("\0")[2], phrase.split("\0")[1])]
        else:
            words = [(w.surface, LATIN.get(w.surface.lower()) or getattr(w.feature, "kana", None) or w.surface)
                     for w in _TAGGER(phrase)]
        for surf, read in words:
            morae = []
            for c in (c for c in kata2hira(read) if KANA_RE.match(c)):
                if c in VOWEL and morae and morae[-1][-1] in VOWEL[c]: morae.append("ー")     # ねぇ = ねー
                elif c in SMALL and morae: morae[-1] += c
                else: morae.append(c)
            for m in morae:
                out.append((surf, m, romaji(m), m in SPECIAL))
    return out


def read_lyrics(path, keep_parens=False, only_parens=False):
    """[(time or None, text)] from an .lrc ("[mm:ss.xx] text") or a plain text file.
    Empty LRC lines are kept (they mark where the previous line ends)."""
    rows = []
    for l in Path(path).read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*\[(\d+):(\d+(?:\.\d+)?)\](.*)", l)
        if l.lstrip().startswith("[") and not m: continue          # [ar:...] and other tags
        t, text = (int(m[1]) * 60 + float(m[2]), m[3]) if m else (None, l)
        if only_parens: text = " ".join(re.findall(r"[（(]([^）)]*)[）)]", text))
        elif not keep_parens: text = re.sub(r"[（(][^）)]*[）)]", " ", text)
        if text.strip() or t is not None: rows.append((t, text.strip()))
    return rows


class CTCAligner:
    name = "vumichien/wav2vec2-large-xlsr-japanese-hiragana"

    def __init__(self, device):
        import torch
        from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
        self.torch = torch
        self.proc = Wav2Vec2Processor.from_pretrained(self.name)
        self.model = Wav2Vec2ForCTC.from_pretrained(self.name).to(device).eval()
        self.vocab = self.proc.tokenizer.get_vocab()
        self.blank = self.proc.tokenizer.pad_token_id
        self.device = device

    def emit(self, y, chunk=20.0, ctx=2.0):
        """Log-posteriors (T, V) of a long signal, computed in chunks with context on both sides.
        Frame f starts at sample 320 f (20 ms frames)."""
        torch = self.torch
        C, X, total, out = int(chunk * 50), int(ctx * 50), (len(y) - 400) // 320 + 1, []
        for f0 in range(0, total, C):
            a, b = max(0, f0 - X), min(total, f0 + C + X)
            iv = self.proc(y[a * 320: b * 320 + 80], sampling_rate=SR, return_tensors="pt").input_values.to(self.device)
            with torch.no_grad():
                lp = torch.log_softmax(self.model(iv).logits.float(), -1)[0].cpu()
            out.append(lp[f0 - a: f0 - a + C])
        return torch.cat(out)

    def align(self, y, morae, lp=None):
        """y: 16 kHz mono float32 (or lp: log-posteriors (T, V) from emit(), then times are 0.02 s x frame);
        morae: list of kana strings -> [(start, end, score)] or None each."""
        import torchaudio.functional as F
        torch = self.torch
        ids, owner = [], []
        for k, m in enumerate(morae):
            for c in m:
                if c == "ー" and "ー" not in self.vocab: continue
                if c in self.vocab: ids.append(self.vocab[c]); owner.append(k)
        if not ids: return [None] * len(morae)
        if lp is None:
            iv = self.proc(y, sampling_rate=SR, return_tensors="pt").input_values.to(self.device)
            with torch.no_grad():
                lp = torch.log_softmax(self.model(iv).logits.float(), -1)
            spf = len(y) / SR / lp.shape[1]
        else: lp, spf = lp[None], 0.02
        T = lp.shape[1]
        if T < len(ids) + sum(a == b for a, b in zip(ids, ids[1:])): return [None] * len(morae)
        lp = lp.cpu()        # the CUDA kernel of forced_align crashes on torch 2.6 (illegal memory access)
        path, _ = F.forced_align(lp, torch.tensor([ids]), blank=self.blank)
        path = path[0].cpu().numpy(); p = lp[0].exp().cpu().numpy()
        # walk the frame path: token index advances on each new non-blank run
        spans, ti, prev = [], -1, self.blank
        for f, tok in enumerate(path):
            if tok != self.blank and tok != prev:
                ti += 1; spans.append([f, f + 1, [p[f, tok]]])
            elif tok != self.blank and tok == prev:
                spans[-1][1] = f + 1; spans[-1][2].append(p[f, tok])
            prev = tok
        if len(spans) != len(ids):      # repeated identical tokens separated by blank are handled above
            return [None] * len(morae)
        res = [None] * len(morae)
        for (a, b, sc), k in zip(spans, owner):
            if res[k] is None: res[k] = [a * spf, b * spf, list(sc)]
            else: res[k][1] = b * spf; res[k][2] += list(sc)
        return [None if r is None else (r[0], r[1], float(np.mean(r[2]))) for r in res]


class QwenAligner:
    name = "Qwen/Qwen3-ForcedAligner-0.6B"

    def __init__(self, device):
        import torch
        from qwen_asr import Qwen3ForcedAligner
        self.m = Qwen3ForcedAligner.from_pretrained(self.name, dtype=torch.bfloat16, device_map=device)
        # feed our own units (morae) instead of nagisa words
        self.m.aligner_processor.tokenize_japanese = lambda text: text.split("|")

    def align(self, y, morae):
        r = self.m.align(audio=(y, SR), text="|".join(morae), language="Japanese")[0]
        items = list(r)
        if len(items) != len(morae): return [None] * len(morae)
        return [(it.start_time, it.end_time) for it in items]


def asr_qwen(device):
    import torch
    from qwen_asr import Qwen3ASRModel
    m = Qwen3ASRModel.from_pretrained("Qwen/Qwen3-ASR-1.7B", dtype=torch.bfloat16, device_map=device,
                                      max_inference_batch_size=8, max_new_tokens=256)
    def run(chunks, language):
        rs = m.transcribe(audio=[(c, SR) for c in chunks], language=language)
        return [r.text for r in rs]
    return run


def asr_whisper(device):
    import torch
    from transformers import pipeline
    pipe = pipeline("automatic-speech-recognition", model="openai/whisper-large-v3",
                    torch_dtype=torch.float16, device=device)
    def run(chunks, language):
        out = []
        for c in chunks:
            r = pipe({"raw": c, "sampling_rate": SR},
                     generate_kwargs={"language": language.lower(), "task": "transcribe"})
            out.append(r["text"].strip())
        return out
    return run


def align_lyrics(al, y, rows, readings, pre, post, min_active=0.04):
    """CTC-align downloaded lyrics. rows = read_lyrics(); returns (segments, per-segment mora results).
    With line times each line gets its own window; without, one window = the whole stem."""
    lp, dur = al.emit(y), len(y) / SR
    if any(t is None for t, _ in rows):
        rows = [(0.0, " ".join(x for _, x in rows)), (dur, "")]
    hop = 320
    rms = np.sqrt((y[: len(y) // hop * hop].reshape(-1, hop) ** 2).mean(1) + 1e-12)
    active = 20 * np.log10(rms / np.percentile(rms, 95) + 1e-9) > -38.0
    segs, res, floor = [], [], 0.0
    for i, (t, text) in enumerate(rows):
        ms = to_morae(text, readings)
        if not ms: continue
        nxt = rows[i + 1][0] if i + 1 < len(rows) else dur
        s, e = max(t - pre, floor, 0.0), min(nxt + post, dur)
        s = int(s * 50 + 0.5) / 50                 # on the 20 ms frame grid
        seg = {"start": round(s, 3), "end": round(e, 3), "text": text, "lrc": t}
        r = [None] * len(ms)
        if active[int(t * 50): int(nxt * 50)].sum() * 0.02 < min_active * len(ms):
            seg["skipped"] = True              # nothing sung in this stem (backing-only line)
        else:
            r = al.align(None, [m[1] for m in ms], lp[int(s * 50): int(e * 50)])
            ok = [x for x in r if x]
            if ok:
                seg["score"] = round(float(np.mean([x[2] for x in ok])), 3)
                floor = s + ok[-1][0] + 0.02
        segs.append(seg); res.append((ms, r))
    return segs, res


def collect(per_seg, out_segs, primary="ctc"):
    """per_seg [(phrase start, morae from to_morae(), {aligner: results})] -> the "morae" list of the output"""
    out = []
    for si, (s, ms, res) in enumerate(per_seg):
        for i, (word, k, rom, sp) in enumerate(ms):
            d = {"text": word, "kana": k, "romaji": rom, "special": bool(sp), "seg": si}
            c = res.get("ctc", [None] * len(ms))[i]
            q = res.get("qwen", [None] * len(ms))[i]
            if c: d.update(start_ctc=round(s + c[0], 3), end_ctc=round(s + c[1], 3), score_ctc=round(c[2], 3))
            if q: d.update(start_qwen=round(s + q[0], 3), end_qwen=round(s + q[1], 3))
            out.append(d)
    for i, d in enumerate(out):
        st = d.get(f"start_{primary}")
        if st is None:
            d["start"] = d["end"] = None; continue
        d["start"] = st
        if primary == "qwen": d["end"] = d["end_qwen"]
        else:
            nxt = next((x.get("start_ctc") for x in out[i + 1: i + 2] if x["seg"] == d["seg"]), None)
            raw = d["end_ctc"]
            d["end"] = round(min(nxt, st + 1.0), 3) if nxt is not None and nxt > st else round(max(raw, min(st + 0.3, out_segs[d["seg"]]["end"])), 3)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wav"); ap.add_argument("out")
    ap.add_argument("--asr", default="whisper", choices=["qwen", "whisper"])
    ap.add_argument("--language", default="Japanese")
    ap.add_argument("--lyrics", help="known lyrics (.lrc with line times, or plain text): skip ASR, align by CTC")
    ap.add_argument("--readings", help='file with lines "surface=kana": readings that override the dictionary')
    ap.add_argument("--keep-parens", action="store_true", help="also align text in brackets (backing vocals)")
    ap.add_argument("--only-parens", action="store_true", help="align only the text in brackets (backing vocals), "
                    "on the backing vocal stem")
    ap.add_argument("--pre", type=float, default=0.3, help="window margin before an LRC line time, s")
    ap.add_argument("--post", type=float, default=0.0, help="window margin after the next LRC line time, s")
    ap.add_argument("--primary", default="ctc", choices=["ctc", "qwen"])
    ap.add_argument("--aligners", default="ctc,qwen")
    ap.add_argument("--max-seg", type=float, default=20.0)
    ap.add_argument("--device", default=None)
    a = ap.parse_args()

    import torch, librosa
    if a.device is None:
        if torch.cuda.is_available():
            free = [torch.cuda.mem_get_info(i)[0] for i in range(torch.cuda.device_count())]
            a.device = f"cuda:{int(np.argmax(free))}"
        else: a.device = "cpu"
    print("device", a.device, file=sys.stderr)
    y, _ = librosa.load(a.wav, sr=SR, mono=True)
    y = y.astype(np.float32)

    if a.lyrics:
        segs, texts, aligners, a.primary = [], [], ["ctc"], "ctc"
    else:
        segs = group_phrases(segments_by_energy(y, a.max_seg), a.max_seg)
        run = (asr_qwen if a.asr == "qwen" else asr_whisper)(a.device)
        texts = run([y[int(s * SR): int(e * SR)] for s, e in segs], a.language)
        del run; torch.cuda.empty_cache()
        aligners = a.aligners.split(",")
    AL = {}
    if "ctc" in aligners: AL["ctc"] = CTCAligner(a.device)
    if "qwen" in aligners: AL["qwen"] = QwenAligner(a.device)

    out_segs, per_seg = [], []
    if a.lyrics:
        readings = dict(l.strip().split("=", 1) for l in open(a.readings, encoding="utf-8") if "=" in l) if a.readings else {}
        out_segs, lres = align_lyrics(AL["ctc"], y, read_lyrics(a.lyrics, a.keep_parens, a.only_parens), readings, a.pre, a.post)
        per_seg = [(sg["start"], ms, {"ctc": r}) for sg, (ms, r) in zip(out_segs, lres)]
    for (s, e), text in zip(segs, texts):
        out_segs.append({"start": round(s, 3), "end": round(e, 3), "text": text})
        ms = to_morae(text)
        chunk = y[int(s * SR): int(e * SR)]
        per_seg.append((s, ms, {k: al.align(chunk, [m[1] for m in ms]) for k, al in AL.items()} if ms else {}))
    out = collect(per_seg, out_segs, a.primary)
    meta = {"wav": str(a.wav), "lyrics": a.lyrics, "asr": None if a.lyrics else ("Qwen/Qwen3-ASR-1.7B" if a.asr == "qwen" else "openai/whisper-large-v3"),
            "aligners": {k: v.name for k, v in AL.items()}, "primary": a.primary}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    json.dump({"meta": meta, "segments": out_segs, "morae": out}, open(a.out, "w"), ensure_ascii=False, indent=1)
    print(f"{len(out_segs)} phrases, {len(out)} morae -> {a.out}", file=sys.stderr)
    for sg in out_segs:
        x = "  SKIPPED (no sound in the stem)" if sg.get("skipped") else f"  score {sg['score']:.2f}" if "score" in sg else ""
        print(f"{sg['start']:7.2f}-{sg['end']:7.2f}  {sg['text']}{x}")


if __name__ == "__main__":
    main()
