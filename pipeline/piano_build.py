"""Assemble the piano arrangement and produce score, MIDI and audio.

Usage: .venv-mir/bin/python pipeline/piano_build.py work/<name> [--no-audio]
       .venv-mir/bin/python pipeline/piano_build.py work/<name> --sections     the song's sections as bar ranges (JSON)
Reads   piano/sections/*.ly  (written by the arrangement step, see pipeline/llm/piano_guide.md; format in
        tools/piano_check.py), piano/header.ly if present (title, tempo text, \\paper settings)
Writes  piano/piano.ly, piano/piano.pdf, piano/piano.mid (LilyPond's MIDI, steady tempo),
        piano/piano_sync.mid (one track, the song's own bar times: plays in sync with mix.wav; voiced by perform():
        tune over bass over inner notes, strong beats, phrase shaping),
        piano/piano_hands.mid (same timing, tracks "right hand" / "left hand": for the falling-notes video, where each
        hand gets its own colour; not voiced, not rendered),
        piano/piano_sync.mp3 and piano/compare.mp3 (original left, piano right) via pipeline/render.py --dynamics
"""
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import miditoolkit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from piano_check import LILYPOND, blocks  # noqa: E402

W = Path(sys.argv[1]).resolve()
P = W / "piano"
D = json.load(open(W / "score/score.json"))
G = D["grid"]
key = D["key"]
TONIC = "c cis d dis e f fis g gis a ais b".split()[key["tonic"]]


FONTS = ROOT / "fonts"
JP_FONT = "Noto Sans JP" if (FONTS / "NotoSansJP-Regular.otf").exists() else None


def header(subtitle):
    """\\header from work/<name>/meta.json: the title as written (kanji and kana, in the Japanese font in fonts/), the
    artist, and what the score is. Without meta.json or the font, the folder name."""
    meta = json.load(open(W / "meta.json", encoding="utf-8")) if (W / "meta.json").exists() else {}
    title, artist = meta.get("title") or W.name, meta.get("artist", "")
    if not JP_FONT and not title.isascii():
        title = W.name
    q = lambda t: t.replace('"', '\\"')
    jp = (lambda t, size=0: f'\\markup \\override #\'(font-name . "{JP_FONT}") \\fontsize #{size} "{q(t)}"') if JP_FONT \
        else (lambda t, size=0: f'"{q(t)}"')
    font = f'#(ly:font-config-add-directory "{FONTS}/")\n' if JP_FONT else ""
    composer = f" composer = {jp(artist)}" if artist and (JP_FONT or artist.isascii()) else ""
    return f'{font}\\header {{ title = {jp(title, 3)} subtitle = "{subtitle}"{composer} tagline = ##f }}'


def assemble():
    secs = []
    for f in (P / "sections").glob("*.ly"):
        text = f.read_text(encoding="utf-8")
        m = re.search(r"%%\s*bars\s+(\d+)\s*-\s*(\d+)", text)
        secs.append((int(m.group(1)), int(m.group(2)), f.name, *blocks(text)))
    secs.sort()
    for (a, b, f, *_), (c, d, g, *_) in zip(secs, secs[1:]):
        if c != b + 1:
            print(f"WARNING: {f} ends at bar {b}, {g} starts at bar {c}")
    head = (P / "header.ly").read_text(encoding="utf-8") if (P / "header.ly").exists() else \
        header("piano")
    glob = f"\\key {TONIC} \\{key['mode']} \\time {G['bpb']}/{G['unit']} \\set Score.currentBarNumber = #{secs[0][0]}"
    rh = "\n".join(f"  % {f}\n  {r}" for _, _, f, r, _ in secs)
    lh = "\n".join(f"  % {f}\n  {l}" for _, _, f, _, l in secs)
    ly = f"""\\version "2.24.0"
{head}
\\score {{
  \\new PianoStaff <<
    \\new Staff = "rh" \\with {{ midiInstrument = "acoustic grand" }} {{ {glob}
{rh}
    }}
    \\new Staff = "lh" \\with {{ midiInstrument = "acoustic grand" }} {{ {glob} \\clef bass
{lh}
    }}
  >>
  \\layout {{ }}
  \\midi {{ \\tempo 4. = 60 \\context {{ \\Staff midiMinimumVolume = #0.4 midiMaximumVolume = #0.9 }} }}
}}
"""
    (P / "piano.ly").write_text(ly, encoding="utf-8")
    return secs[0][0]


def sync_midi(first_bar, src=None, dst=None, tracks=(("", "piano", 0),)):
    """tracks whose tempo map follows the song's bar times (as score.py does for score.mid), so they play in sync
    with mix.wav. tracks: (LilyPond staff name prefix, output track name, program); the first prefix a staff's
    track name starts with wins, staves with the same output name are merged ("" catches everything)."""
    m = miditoolkit.MidiFile(str(src or next(P.glob("piano.mid*"))))
    S = G["bpb"] * G["div"]
    bar_t = m.ticks_per_beat * 4 * G["bpb"] // G["unit"]
    bars = G["bars"]
    out = miditoolkit.MidiFile(ticks_per_beat=m.ticks_per_beat)
    out.time_signature_changes = [miditoolkit.TimeSignature(G["bpb"], G["unit"], 0)]
    q = bar_t / m.ticks_per_beat
    # MIDI tick 0 = the start of first_bar; tick time must equal audio time from the first bar at or after 0 s
    k0 = first_bar - 1
    for k in range(k0, len(bars) - 1):
        out.tempo_changes.append(miditoolkit.TempoChange(60 * q / (bars[k + 1] - bars[k]), (k - k0) * bar_t))
    if bars[k0] < 0:   # squeeze the part before the audio starts
        dur = (bars[k0 + 1] - bars[k0]) / S
        z0 = math.ceil(-bars[k0] / dur)
        lead = max(bars[k0] + z0 * dur, 1e-3)
        st = bar_t / S
        out.tempo_changes[0] = miditoolkit.TempoChange(60 * (z0 * st / m.ticks_per_beat) / lead, 0)
        out.tempo_changes.insert(1, miditoolkit.TempoChange(60 * q / (bars[k0 + 1] - bars[k0]), int(z0 * st)))
    elif bars[k0] > 0:  # silence before the first bar
        out.tempo_changes.insert(0, miditoolkit.TempoChange(60 * q / bars[k0], 0))
        for t in out.tempo_changes[1:]:
            t.time += bar_t
    shift = bar_t if bars[k0] > 0 else 0
    insts = {}
    for i in m.instruments:
        pre, nm, prog = next(t for t in tracks if (i.name or "").startswith(t[0]))
        inst = insts.setdefault(nm, miditoolkit.Instrument(program=prog, name=nm))
        inst.notes += [miditoolkit.Note(n.velocity, n.pitch, n.start + shift, n.end + shift) for n in i.notes]
        inst.control_changes += [miditoolkit.ControlChange(c.number, c.value, c.time + shift) for c in i.control_changes]
    for inst in insts.values():
        inst.notes.sort(key=lambda n: (n.start, n.pitch))
        inst.control_changes.sort(key=lambda c: c.time)
    out.instruments = list(insts.values())
    out.dump(str(dst or P / "piano_sync.mid"))
    return out


def perform(path):
    """Give the flat LilyPond MIDI a pianist's balance, as a player would without being told: LilyPond sets one
    velocity per dynamic mark, so tune, bass and inner notes, strong and weak beats all sound alike. Kept from the
    score: the dynamic level (the written velocity is the base). Added:
      tune    the top voice (highest note at its onset, with no higher note still held) sings over the rest; within a
              phrase it rises a little towards its high notes and eases off on the phrase's last note
      bass    the lowest note of an onset below C3: under the tune, firm on the bar's strong beats, light elsewhere
      inner   every other note (chords, figures): well under the tune, the off-beats lightest
      metre   strong beats of the bar a little heavier
    A small deterministic spread keeps repeated notes from sounding mechanical."""
    m = miditoolkit.MidiFile(str(path))
    bar_t = m.ticks_per_beat * 4 * G["bpb"] // G["unit"]
    beat_t = bar_t // (G["bpb"] // 3 if G["bpb"] % 3 == 0 and G["bpb"] > 3 else G["bpb"])  # 6/8: 2 beats, 4/4: 4
    for inst in m.instruments:
        ns = sorted(inst.notes, key=lambda n: (n.start, -n.pitch))
        on = {}
        for n in ns:
            on.setdefault(n.start, []).append(n)
        tune = set()
        for t, grp in on.items():
            top = max(grp, key=lambda n: n.pitch)
            held = [n for n in ns if n.start < t < n.end - m.ticks_per_beat // 16 and n.pitch > top.pitch]
            if top.pitch >= 55 and not held:
                tune.add(id(top))
        # phrases of the tune: a gap of more than a beat ends one
        tn = [n for n in ns if id(n) in tune]
        phrases, cur = [], []
        for n in tn:
            if cur and n.start - max(x.end for x in cur) > beat_t:
                phrases.append(cur)
                cur = []
            cur.append(n)
        if cur:
            phrases.append(cur)
        shape = {}
        for ph in phrases:
            mean = sum(n.pitch for n in ph) / len(ph)
            for n in ph:
                shape[id(n)] = max(-6, min(6, 0.6 * (n.pitch - mean)))
            if len(ph) > 2:
                shape[id(ph[-1])] = shape[id(ph[-1])] - 6
        for i, n in enumerate(ns):
            pos = n.start % bar_t
            strong = 2 if pos == 0 else 1 if pos % beat_t == 0 else 0
            lowest = min(on[n.start], key=lambda x: x.pitch)
            spread = (i * 7919) % 5 - 2
            if id(n) in tune:
                v = n.velocity + shape.get(id(n), 0) + 3 * strong
            elif n is lowest and n.pitch < 48:
                v = n.velocity - 20 + 5 * strong - (4 if strong == 0 else 0)
            else:
                v = n.velocity - 26 + 3 * strong - (3 if strong == 0 else 0)
            n.velocity = int(max(20, min(118, round(v + spread))))
    m.dump(str(path))


def sections(size=12):
    """[first, last, label] per section of score.json, long ones cut into near-equal parts of at most size bars"""
    nb = len(G["bars"]) - 1
    sec = D["sections"] + [dict(bar=nb + 1, label="end")]
    out = []
    for s, t in zip(sec, sec[1:]):
        n = t["bar"] - s["bar"]
        k = -(-n // size)
        for i in range(k):
            a = s["bar"] + i * n // k
            out.append([a, s["bar"] + (i + 1) * n // k - 1, s["label"]])
    return out


def main():
    if "--sections" in sys.argv:
        print(json.dumps(sections()))
        return
    first = assemble()
    r = subprocess.run([str(LILYPOND), "-dno-point-and-click", "-o", str(P / "piano"), str(P / "piano.ly")],
                       capture_output=True, text=True)
    (P / "lilypond.log").write_text(r.stderr)
    warn = [l for l in r.stderr.splitlines() if re.search(r"warning|error", l, re.I)]
    print(f"lilypond exit {r.returncode}, {len(warn)} warnings/errors (piano/lilypond.log)")
    if r.returncode:
        sys.exit(1)
    sync_midi(first)
    perform(P / "piano_sync.mid")
    sync_midi(first, dst=P / "piano_hands.mid", tracks=(("rh", "right hand", 0), ("lh", "left hand", 0), ("", "piano", 0)))
    if "--no-audio" not in sys.argv:
        subprocess.run([sys.executable, ROOT / "pipeline/render.py", W, P / "piano_sync.mid", "--dynamics"], check=True)
    print("wrote", P / "piano.pdf", P / "piano_sync.mid", "" if "--no-audio" in sys.argv else P / "compare.mp3")


if __name__ == "__main__":
    main()
