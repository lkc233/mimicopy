# Instrumentation inventory, phase 1: the interface contract

Binding for everyone building phase 1 of `docs/INVENTORY_PLAN.md` (sections 2.1, 2.2, 2.3 "第 1 期", 2.6 and
"三、用户的决定"). Each piece below has one owner. Pieces meet only through the files and functions named here. If
you need something this contract does not give you, add it to your own file. Do not change another piece's interface.

**Phase 1 scope.** Phase 1 only measures, prints, decides and checks the inventory. It does not change `build_parts`,
any existing `notes/*.mid`, `notes/*_llm/`, `score/*` content (apart from the read-only display in section 9), or how
parts are made. When `inventory.json` is missing, every existing step behaves exactly as it does today.

**Generic only.** No song name, bar number, instrument choice or threshold may be tuned to a test song. Every constant is a named module-level constant with a one-line reason.

**Style.** Each tool starts with a module docstring that gives its usage, inputs, outputs and the meaning of every
printed column, as in `tools/inst_sheet.py`. The code is dense, and each tool ends with "It decides nothing." where
that is true.

## 0. Common conventions

- `W = work/<N>`. Every tool takes `W` as its first argument, e.g. `.venv-mir/bin/python tools/inv_sheet.py work/<N>`.
- **Bars** are numbered from 1. Bar `k` spans `grid.bars[k-1] .. grid.bars[k]` seconds (times below 0 are clamped to
  0), and `nb = len(bars) - 1`. **A range** is `[a, b]` with both ends included. **A list of ranges** is sorted, the
  ranges do not overlap, and each range lies inside `1..nb`.
- **The grid** comes from `instruments.grid(W)`. It parses `pipeline/score.py` with `ast`, takes the top-level
  functions `cluster_base` and `build_grid` and `exec`s them in a namespace that holds `np`. It then returns
  `build_grid(W/"beat/beats.tsv", soundfile.info(W/"mix.wav").duration)`. This is the same call `score.py` makes, so
  the bars are identical, and it works before `score.py` has ever run. `score.py` is never imported, because its
  module code reads `sys.argv` and creates directories. If `W/score/grid.json` exists and differs from the computed
  grid by more than 1 ms on any bar line, `inv_measure` prints `WARNING grid differs from score/grid.json`.
- **Sections** come from `instruments.sections(W, bars)`. It uses `struct/mix.json` and the same rule as
  `score.py main()`. Each section starts at bar index `k = argmin|bars[:-1] - start|`. When two sections get the same
  `k`, the earlier one is dropped. Section `i` covers bars `k_i+1 .. k_{i+1}`, and the last section ends at `nb`.
  Each section is returned as `{"i": 0, "label": "chorus", "n": 2, "name": "chorus 2", "bars": [a, b]}`, where `n`
  counts how many times `label` has occurred so far.
- **Source ids** are listed in this order:
  1. `mix` (`mix.wav`);
  2. `inst` (`sep/instrumental.wav`);
  3. the SW stems `vocals drums bass guitar piano other` (`sep/sw/<s>.wav`);
  4. then, for every SW stem file that has 2 channels, `<s>.L` (channel 0) and `<s>.R` (the last channel), cut from
     that stereo file in memory.

  A missing file means the source is left out. The existing `sep/sw/*_L.wav` files are not read and are not written.
  A stem source and the mix are analysed as the mean of their channels. Only `instruments.sources(W)` produces this
  list.
- **MuScriptor run per source** (a missing file gives `null`):

  | source | run file |
  |---|---|
  | `mix` | `notes/mix_muscriptor.mid` |
  | `inst` | `notes/inst_muscriptor.mid` |
  | stem `<s>` | `notes/stem_<s>_muscriptor.mid` |
  | `<s>.L` / `<s>.R` | `notes/stem_<s>_L_muscriptor.mid` / `notes/stem_<s>_R_muscriptor.mid` |
  | `piano` | additionally `notes/probe_piano_muscriptor.mid` (section 9) |

  For `piano`, the probe file is used when `stem_piano_muscriptor.mid` does not exist.
- A label is the MIDI track name with spaces replaced by `_`, for example `organ` or `distorted_electric_guitar`. A
  drum track is labelled `drums`. Labels are not mapped through `family()`.
- **dB reference.** Every level is `10*log10(power / P_mix)`, where `P_mix` is the mean power of the whole `mix.wav`
  averaged over its channels. Frames for levels are RMS frames of 2048 samples with a hop of 512, at 22050 Hz; the
  frame power of a whole file (mix, inst, a stem) is the mean of its channels' frame powers (the same convention as
  `P_mix`, so a stem and its `.L` / `.R` are on one scale), a `.L` / `.R` source's is that channel's.
- **The tag frame rate** is 10 frames per second. Tag frame `j` covers `[j/10, (j+1)/10)` seconds.
- **Files under `W/inventory/`** are `tags.npz`, `measure.json`, `draft.json`, `prev.json`, `review_*.json`,
  `listen.mp3`, `listen.txt` and `residual_<stem>.mp3`. **Files under `W/`** are `inventory.json` and `inventory.txt`.
- **sha** means the sha1 of the file's bytes, written as hex.
- **"未用"** is the literal string printed wherever PE-A is absent. When `tags.npz` is missing, PANNs is shown as "未用"
  in the same way.

## 1. Vocabulary: `pipeline/inventory_vocab.json` and `pipeline/instruments.py`

```
{"version": 1,
 "panns_extra": ["Music", "Singing", "Speech", "Musical instrument", "Keyboard (musical)", "Plucked string instrument",
                 "Bowed string instrument", "Wind instrument, woodwind instrument", "Percussion", "Sampler"],
 "instruments": {"<key>": {<entry>}, ...}}
```

Each entry has these fields. Fields marked with `*` are required.

| field | type and meaning |
|---|---|
| `family*` | one of `vocal winds brass keys organ synth guitar plucked strings bass perc drums` |
| `role_hint*` | one of the roles in section 5 |
| `gm*` | int, 0-127, the GM program; drums use 0 |
| `muscriptor*` | list of names from `MT3_GROUPS`; may be empty only for `drums`-family entries |
| `approx` | bool, default false: true when no MT3 group really matches the instrument |
| `panns*` | list of exact AudioSet labels from `models/panns/class_labels_indices.csv`; may be `[]` |
| `pea*` | 2-3 English text prompts |
| `render*` | a `render.LIB` key (`drums bass guitar piano vocal violin string`) or `"gm"` |
| `clef*` | `treble`, `bass`, `treble_8`, `grand` or `perc` |
| `range*` | `[lo, hi]` MIDI pitches; `[35, 81]` for drums |
| `max_poly*` | int |
| `confusable` | the name of a group of entries that are easy to mistake for each other (`sustain_keys`, `bright_pluck`, ...), or `null` |
| `engrave*` | `["Organ", "Org."]`: English full name and abbreviation, as the user decided |
| `zh*` | the Chinese display name, used in `inventory.txt` |

The 32 starter keys, all of them generic:

```
acoustic_piano electric_piano organ synth_lead synth_pad synth_strings synth_arp synth_bass
acoustic_guitar electric_guitar_clean electric_guitar_distorted electric_bass acoustic_bass
string_section violin cello harp brass_section trumpet saxophone flute glockenspiel choir
drum_kit drum_machine percussion timpani shamisen koto shakuhachi shinobue taiko
```

`unlisted` is reserved and is not an entry (see section 5).

`pipeline/instruments.py` uses only the standard library at import time. It imports numpy and soundfile only inside
the functions that need them, so it can be imported from `.venv-mir` and `.venv-tag`.

```
ROOT, VOCAB_FILE                       # repo root; pipeline/inventory_vocab.json
MT3_GROUPS: tuple[str, ...]            # the 34 names of muscriptor/tokenizer/mt3.py MT3_FULL_PLUS_GROUP_NAMES, in order
FAMILIES, ROLES, KINDS: tuple[str, ...]        # KINDS = ("stereo_one", "two", "one", "mixed")
vocab() -> dict[str, dict]             # all entries, with the defaults filled in (approx=False, confusable=None)
entry(key: str) -> dict                # KeyError naming the 3 closest keys (difflib)
confusable(key: str) -> list[str]      # the other keys in the same confusable group
by_muscriptor(label: str) -> list[str] # the keys whose muscriptor list contains this label
panns_classes() -> list[str]           # sorted union of every entry's panns list and panns_extra: the "instrument subset"
pea_prompts() -> list[tuple[str, str]] # (key, prompt) for every prompt, in key order
vocab_sha() -> str
validate() -> list[str]                # problems in the vocabulary file ([] = ok): unknown family, role, MT3 group, missing
                                       # field; a PANNs label is checked only when the csv exists
sources(W) -> list[dict]               # [{"id": "other.L", "stem": "other", "ch": "L", "file": Path, "run": Path|None}]
grid(W) -> dict                        # see section 0; the keys are those build_grid returns
sections(W, bars) -> list[dict]        # see section 0
ranges_to_set(r: list) -> set[int]; set_to_ranges(s) -> list[list[int]]
load_inventory(W) -> dict | None       # W/inventory.json, or None when the file is missing
ear_lines(W) -> tuple[list[dict], list[str]]   # the "## 配器" rules from section 5, and parse errors as "line n: ..."
track_parts(inv: dict, parts: list[str]) -> dict[str, list[str]]   # part name -> track ids (section 9)
```

## 2. `tools/inv_tags.py`: audio tagging on the GPU (new env `.venv-tag`)

**Environment.** Build the environment with uv on Python 3.11:
`uv venv .venv-tag -p 3.11` followed by `uv pip install`. The packages are torch 2.6.0+cu124, torchaudio 2.6.0,
numpy, soundfile, librosa and torchlibrosa. For PE-A, also install `perception_models` at commit 3e352cca (pinned in `env/tag.txt`) with
torchdata 0.11.0, torchcodec 0.2.1+cu124, timm 1.0.15 and decord 0.6.0.

**Weights.** `setup.sh` builds the environment from `env/tag.txt` and downloads:
- `models/panns/Cnn14_DecisionLevelMax_mAP=0.385.pth` (Zenodo 3987831) and `models/panns/class_labels_indices.csv`
  (AudioSet); `models/panns` is a symlink to `models/weights/panns`.
- The PE-A-Frame base weights come from Hugging Face into the normal cache on the first run.

**Usage.** `.venv-tag/bin/python tools/inv_tags.py work/<N> [--device cuda|cpu] [--no-pea]`. It runs on the GPU,
usually as the step `inv_tags` of run.py.

**Logging.** The log first prints `torch.__version__`, `torch.version.cuda` and the device. If cuda was asked for but
`torch.cuda.is_available()` is false, it prints `WARNING running on CPU` and continues.

**PANNs.** Import `Cnn14_DecisionLevelMax` from the installed `panns_inference/models.py` with
`importlib.util.spec_from_file_location`. Do not import the package itself: its `__init__` calls wget at import.
- Model settings: sr=32000, window_size=1024, hop_size=320, mel_bins=64, fmin=50, fmax=14000, classes_num=527.
- Input: each source as mono at 32 kHz, in chunks of 60 s.
- Output: `framewise_output` (100 fps), max-pooled to 10 fps.

**PE-A-Frame** (optional): compute one frame-level audio-text similarity per prompt in `instruments.pea_prompts()`.
Use fp16 and run the prompts one after another, so that a single 8 GB GPU is enough. Average the result onto the
10 fps grid. On any failure (import, weights, CUDA out of memory), or with `--no-pea`, the `pea` arrays are left out,
`pea_error` is written, and the exit code is still 0.

**Output.** `W/inventory/tags.npz`, written with `np.savez_compressed`. `S` = number of sources and
`T = ceil(mix duration * 10)`; a source shorter than the mix is padded with 0.

| array | dtype, shape | content |
|---|---|---|
| `sources` | str (S,) | source ids, in the order of `instruments.sources(W)` |
| `fps` | float64 () | 10.0 |
| `panns` | float16 (S, T, 527) | sigmoid probabilities for all 527 classes |
| `panns_classes` | str (527,) | the labels, in csv order |
| `pea` | float16 (S, T, P) | similarity per prompt. *optional* |
| `pea_prompts` | str (P,) | the prompt text. *optional* |
| `pea_vocab` | str (P,) | the vocabulary key of each prompt. *optional* |
| `pea_error` | str () | why PE-A is absent. Present only when `pea` is absent |
| `meta` | str () | JSON: `{"mix_sha", "vocab_sha", "panns_ckpt", "pea_model", "device", "seconds", "torch"}` |

## 3. `tools/inv_measure.py`: measurement (`.venv-mir`, CPU only)

**Usage.** `.venv-mir/bin/python tools/inv_measure.py work/<N>`. It reads the sources, `tags.npz` (if present), the
MuScriptor runs, `beat/beats.tsv` and `struct/mix.json`. It writes `W/inventory/measure.json` (with
`ensure_ascii=False`, no indentation). It prints one line per source and a final line
`measure: <S> sources, <nb> bars, <K> sections, PANNs ok|未用, PE-A ok|未用`.

**Structure.**

```
{"version": 1, "name": "<N>",
 "inputs": {"tags_sha": str|null, "vocab_sha": str, "mix_sha": str, "grid": "instruments.grid",
            "runs": {"<src id>": sha1 of its MuScriptor run}},
 "panns": bool, "pea": bool, "pea_note": "" | "未用: <pea_error or 'tags.npz missing'>",
 "grid": {"bars": [...], "bpb": int, "unit": int, "nb": int},
 "sections": [<sections(W, bars)>],
 "sources": [{"id", "stem", "ch", "file", "run", "stereo": bool, "one_label": str|null}],
             # stereo = a stem with 2 channels (lr_* are filled); one_label = the run's label when one pitched label
             # holds >= 95 % of its pitched notes over the song (the stem's timbre class, not per-section evidence)
 "bars": {"<src id>": [<rec>, ... nb records, bar 1 first]},
 "sec":  {"<src id>": [<rec>, ... one per section]},
 "song": {"<src id>": <rec>},
 "cross": [{"sec": i, "a": id, "b": id, "chroma": r, "onset": r, "env": r, "ddb": dB, "n": bars}, ...]}
```

`<rec>` holds the fields below. A value that cannot be computed is `null`. dB values are rounded to 0.1 and other
values to 0.01.

| field | definition, over the frames of the bar, section or song |
|---|---|
| `db` | mean frame power, in dB re `P_mix` |
| `peak_db` | mean power of the loudest 10 % of the frames, in dB re `P_mix` |
| `active` | the share of frames with a level above `ACTIVE_DB = -40` |
| `lr_wave` | Pearson r between the L and R samples. Stereo stems only |
| `lr_chroma` | Pearson r between the flattened `chroma_cqt` of L and of R, at hop 2205 (10 fps). Stereo stems only |
| `pan_db` | `10*log10(P_L / P_R)`; a positive value means louder on the left. Stereo stems only |
| `side_db` | power of `(L - R) / 2`, in dB re `P_mix`. Stereo stems only |
| `panns` | `[[label, p], ...]` top 5, taken only from `panns_classes()` without `Music` and `Musical instrument` (on almost every frame); `p` is the mean over the tag frames. `null` when tags are absent |
| `pea` | `[[vocab key, z], ...]` top 5 (see below); `null` when PE-A is absent |
| `mus` | `{label: share}` of the notes of this source's run that start here, sorted by share and adding up to 1. `null` when there is no run |
| `mus_n` | the number of those notes |
| `range` | `[lo, hi]` of the pitched notes that start here, or `null` |
| `poly` | the 90th percentile of the number of pitched run notes sounding at once, sampled at 20 Hz where at least one note sounds, or `null` |

**PE-A z.** Start from `m[src, bar, prompt]`, the mean similarity over the bar. Each vocabulary key gets the maximum
over its prompts; these key values are z-scored across the keys within each source and bar (a zero-shot ranking). A
section's z is the mean of its bars' z. (A z per prompt across sources and bars, the first version, is not comparable
between keys: a prompt with a narrow spread got a high z on any source of its family.)

**cross.** At most one entry per section and per pair of stems, under these conditions:
- `mix` and `inst` are excluded, and so is a stem paired with itself or its own `.L` / `.R` (lrW / lrC say that);
- both sources have section `peak_db > -40`, and at least 2 bars of the section where both bar `peak_db > -40`;
  every value is computed over those bars only;
- of the stem / channel combinations of the two stems, the one with the highest of `chroma`, `onset`, `env` is kept,
  when that value is `>= 0.5`.

`chroma` is the Pearson r of the flattened 10 fps chroma. `onset` is the Pearson r of `librosa.onset.onset_strength`
at hop 512. `env` is the Pearson r of the level frames in dB (floor -80). `ddb` is the level of `b` minus that of `a`,
in dB, and `n` the number of bars. The thresholds above only decide what is stored.

## 4. `tools/inv_sheet.py`: the evidence sheet (`.venv-mir`)

It reads only `measure.json`, and decides nothing.

```
inv_sheet.py work/<N> [--sec i j] [--all] [--full]   per-section table (default)
inv_sheet.py work/<N> --src <id> [--bars a b]        one line per bar for one source
inv_sheet.py work/<N> --cross [--min 0.7]            cross-source table, per section
inv_sheet.py work/<N> --sources                      id, file, run, stereo, song db
```

**Default table.** The first line is `# <N>: <nb> bars, <K> sections, <S> sources; PANNs ok|未用; PE-A ok|未用`.
Then comes a block per section:

```
[chorus 2  b25-32  s5]
 src         dB   pk  act   lrW  lrC  pan side  PANNs                         PE-A(z)              MuScriptor
 other      -12   -8  .98   .31  .88   +1  -15  Organ .41 Synthesizer .22 ..  organ 2.9 synth_pad 1.4  organ 81% synth_lead 9%
 other.L    -14   -9  .97     -    -    -    -  ...
 cross: other.L~other.R c.88 o.62   other.L~piano c.86 o.40
```

- Rows are shown only for sources with section `peak_db > -40`; `--all` shows every source. `mix` and `inst` are
  always shown.
- `-` means the value does not apply. `未用` fills the PANNs and PE-A columns when those tags are absent.
- PANNs shows its top 3, PE-A its top 2, and MuScriptor the labels with at least 5 %, up to 3 of them. `--full` shows
  all 5 and adds the `range` and `poly` columns. A source whose run has `one_label` shows `=<label> (n)`, and the
  header lists those runs.
- The `cross:` line lists the section's pairs with `chroma`, `onset` or `env > 0.7`, as
  `a~b c<chroma> o<onset> e<env> d<ddb> n<bars>`.

**`--src`** prints `[<id>  b<a>-<b>]` and then one line per bar:
`bar sec dB pk act lrW lrC pan side PANNs PE-A MuScriptor range poly`. The `sec` column is the section's name, printed
on the first bar of the section and on no other bar.

**`--cross`** prints, per section, one line per stored pair that reaches `--min`, sorted by r:
`  other.L ~ piano   chroma .86  onset .40  env .80  b-a  -3 dB  bars 8`.

## 5. `inventory.json`, `inventory.txt` and the "## 配器" lines

**Who writes them.**
- `W/inventory.json` is the only state file. Claude writes it and a person may edit it.
- `W/inventory/draft.json` has the same schema.
- `W/inventory.txt` is generated by `inv_check.py --txt` and never written by hand.

```
{"version": 1, "measure_sha": "<sha of inventory/measure.json>", "count": <len(tracks)>,
 "vocals": ["vocal", "backing vocal"],              # the sung parts heard; they are not tracks
 "tracks": [{
   "id": "organ",                                    # unique, [a-z0-9_]+; vocab key + _L/_R/_2...; never renamed on reruns
   "vocab": "organ" | "unlisted", "nearest": "<vocab key>",   # nearest is required iff vocab == "unlisted"
   "name": "风琴", "role": "chords",
   "stereo": "wide" | "left" | "right" | "center",   # optional
   "pair": "<id>",                                   # optional; must point back
   "sources": [{"src": "<SW stem>", "ch": "LR" | "L" | "R", "bars": [[a, b], ...], "share": "main" | "also"}],
   "bars": [[a, b], ...],                            # when it plays = the union of its sources' bars
   "muscriptor": ["organ", ...], "model": "muscriptor" | "transkun" | "none",
   "aliases": ["other_L", "other_R"],                # existing part names / notes/<alias>_llm dirs this track continues
   "confidence": "high" | "medium" | "low",
   "why": "<evidence: names of columns and their values>",
   "listen": "<question for the listener>",          # required when confidence != high
   "heard": false}],
 "sources": {"<stem>": {"split_by_bars": {"stereo_one" | "two" | "one" | "mixed": [[a, b], ...]}}},
 "residue": [{"src": "<stem>", "ch": "LR" | "L" | "R", "bars": [[a, b]], "what": "人声串音"}],
 "absent": [{"vocab": "<key>", "why": "..."}],
 "uncertain": ["..."]}
```

**Field rules.**
- `role` is one of `melody solo counter chords pad rhythm riff arp bass perc fx`.
- `src` is one of the six SW stems.
- `model: "transkun"` is allowed only when `vocab == "acoustic_piano"` and every source is `piano`.
- `share` defaults to `"main"`.
- `sources[<stem>].split_by_bars` is required for every stereo stem that a track claims, and its ranges cover every
  bar any track claims on that stem. The four kinds:
  - `stereo_one`: one instrument across L and R;
  - `two`: different instruments in L and R;
  - `one`: one instrument, centred;
  - `mixed`: several instruments that the channels do not separate.

**`inventory.txt`** is written in Chinese, because it is read by people.
- Line 1 is `本曲 <count> 件乐器 + 人声（<vocals joined by 、>）` (or `+ 无人声`).
- Next comes one line per track:
  `<k>. <name> <id> [<vocab>]  <src> <ch>[，<src> <ch> b<a>-<b>（also）]  b<ranges>  <stereo>  把握 <confidence>`.
- Then the line `残留：` and one line per residue entry, and `没有：` with the absent keys.
- Last comes the line `待听：` and one line per track with `listen`, numbered `Q1..Qn` in track order:
  `Q<n> <id>：<listen>  → inventory/listen.txt Q<n>`. After that come the `uncertain` entries.

**"## 配器" in `W/ear_checks.md`.** The section runs from that heading to the next `## ` heading. Blank lines are
skipped, and everything after `#` is a comment. `<x>` is a track `id` or `vocab` key. `<ch>` is `L`, `R`, `LR` or
`L+R` (`L+R` means `LR`). `<bars>` is `a-b[,a-b...]`.

```
+ <x>: <src> <ch> <bars>                  x plays from that source channel in those bars
- <x>                                     no track is x
- <x>: <bars>                             x does not play in those bars
= <x>: <src> <ch>[+<src> <ch>...] [<kind>]   one track x has all these sources; kind applies to each named stereo stem
<src> <bars>: <kind>                      sources[src].split_by_bars[kind] covers these bars
```

These lines and every `heard: true` track are ground truth. The workflow must satisfy them and must not edit them.
There is no gate: the pipeline does not wait for anyone to listen.

## 6. `tools/inv_check.py`: checks and SUMMARY (`.venv-mir`)

**Usage.** `inv_check.py work/<N> [file] [--txt] [--quiet]`. The default file is `W/inventory.json`. `--txt` writes
`W/inventory.txt` when there are no ERRs. `--quiet` prints only the ERRs and the SUMMARY line. Each report line has
the form `ERR <code> <where>: <message>` or `WARN <code> ...`. The exit code is 1 when there is at least one ERR.

| code | level | check |
|---|---|---|
| `format` | ERR | it is JSON; the schema in section 5 holds (types, enums, required fields, ranges inside `1..nb`, unique ids, `count`, `bars` = union of the sources' bars, `nearest`, `listen`, transkun rule, `split_by_bars` cover) |
| `vocab` | ERR | `vocab` is a key of `instruments.vocab()` or `unlisted`; every `muscriptor` name is in `MT3_GROUPS` |
| `pair` | ERR | `pair` points to an existing id that points back |
| `cover` | ERR | every non-mix and non-inst source with a section where `peak_db > -40` and `active > 0.5` is claimed in that section (rules below) |
| `ear` | ERR | every "## 配器" line holds; an unparsable line is an ERR as well. A track's channels on a stem are the union of its source entries there (entries `L` and `R` hold for `LR`) |
| `heard` | ERR | when `inventory/prev.json` exists: every track it marks `heard: true` is present and unchanged except `aliases` (which may only grow) |
| `ids` | ERR | when `prev.json` exists: no id of prev is gone without appearing in some track's `aliases` |
| `stale` | WARN | `measure_sha` differs from the sha of the current `measure.json`, or a MuScriptor run changed, appeared or went since `measure.json` |
| `quiet` | WARN | a track plays in a bar where its main source's bar `db < -50` |
| `gap` | WARN | a source is loud and active (bar `peak_db > -40`, `active > 0.5`) in 2 or more bars in a row that no claim covers |
| `kind` | WARN | `split_by_bars` disagrees with the tracks (`two`: an L track and another R track; `stereo_one` / `one`: tracks on both channels; `mixed`: two tracks or more), a track's `stereo` with its channels, or a kind with the section's lrW / lrC by a wide margin |
| `twoinone` | WARN | two tracks share a source channel in bars where that stereo stem's kind is not `mixed`, or neither `why` names the other track |

**Claim rules for `cover`.**
- A `src` with `ch: LR` claims `src`, `src.L` and `src.R`.
- A `src` with `ch: L` claims `src.L` and `src`, and `R` likewise.
- `residue` entries claim in the same way.
- `vocals` (and `vocals.L` and `vocals.R`) count as claimed when `vocals` is non-empty.
- A claim counts for a section only if its bars overlap that section.

**The last line**, always printed:
`SUMMARY inventory <file>: OK|FAIL errors=<E> warnings=<W> tracks=<n> cover=<claimed>/<active> ear=<held>/<lines> pea=ok|未用`.

## 7. `tools/inv_listen.py`: listening files (`.venv-mir` and ffmpeg from `run.FFMPEG_BIN`)

**Usage.** `inv_listen.py work/<N> [--max-clips 60]`. It reads `inventory.json`, `measure.json` and the sources.

**What goes into `listen.mp3`** (44.1 kHz, stereo, 192 kbps). Every clip is at most 8 s long. Each clip has 20 ms
fades and is levelled to -20 dBFS RMS (the gain is recorded). Clips are separated by a 0.25 s 880 Hz beep and 0.4 s of
silence. A single channel is played in both ears. The clips, in this order:

1. **`Q<n>`**, one per track with `listen`, in track order: the track's loudest 8 s, from its main source.
2. **Per track, in track order:**
   - `loudest`: the 8 s window of the main source channel that has the highest `db`, inside `bars`;
   - `entry`: 2 s before and 6 s after the first bar of each range;
   - `absent`: the bar outside `bars` where the same source has the highest `db`.
3. **Per stereo stem in `sources`:** for each `split_by_bars` kind, the loudest bar of that kind as L, R and LR, 4 s
   each.

**Residuals.** `residual_<stem>.mp3` is written for each SW stem except `vocals`. For every bar, the channels claimed
there by any track or residue entry are muted (an LR claim mutes the whole stem). Bars where nothing is left, or where
what is left has a bar `peak_db <= -40`, are cut out. The remaining runs are joined, with a beep between them. When
nothing remains, the stem gets no file, and `listen.txt` says `residual_<stem>: nothing left`.

**`listen.txt`** has a header line
`# listen.mp3 <mm:ss>, <n> clips; beep between clips; a single channel plays in both ears`, and then one line per clip:
`<Q1|C1..>  <mm:ss>-<mm:ss>  <track id|stem>  <question|loudest|entry|absent|L|R|LR>  <src>[.<ch>]  b<a>-<b>  song <t0>-<t1>s  gain <g> dB  [<listen text>]`.
After the clips comes one block per residual, with its runs: `b<a>-<b> <channels left>  <mm:ss>`.

## 8. `pipeline/llm/inventory.js` and `pipeline/llm/inventory_guide.md`

**Arguments.** `args: {root, name, review = true, per_review = 3}`. The script follows the style of
`inst_transcribe.js`: it exports `meta` and builds commands from `PY = cd root && .venv-mir/bin/python`.

**Phases.**
1. **Prepare** (low effort). Stop if `measure.json` is missing, and say to run run.py `--steps inv_tags,inv_measure`.
   If `inventory.json` exists, copy it to `inventory/prev.json`.
2. **Draft** (1 agent). It reads the guide, the vocabulary, "## 配器", `prev.json` and the outputs of `inv_sheet`
   (default and `--cross`, plus `--src` where it needs detail). It writes `inventory/draft.json` and runs `inv_check`
   on it. It returns `{sections: [{i, name, bars}], count, remarks}`.
3. **Review** (skipped when `review` is false). One agent per `per_review` consecutive sections, from the draft's
   `sections`; there are 2 or 3 sections per agent. Each agent reads `draft.json` and the sheet with `--sec i j` and
   `--src <id> --bars`. It writes `inventory/review_<i>-<j>.json` as
   `{issues: [{kind: missing|leak|bars|merge|split|name|stereo, track, src, bars, evidence, proposal}]}` and writes
   nothing else.
4. **Merge** (1 agent). It reads the draft, all reviews, "## 配器" and `prev.json`, and writes
   `inventory/merged.json`. It keeps the prev ids, adds old names to `aliases`, and keeps `heard` tracks exactly.
5. **Check** (low effort). It runs `inv_check.py work/<N> work/<N>/inventory/merged.json --txt`, and only when that
   passes moves `merged.json` to `inventory.json`; it returns the SUMMARY line and the ERR lines. When the check fails,
   Merge runs again with those ERR lines and Check runs once more. There are at most 2 check rounds; after that the
   workflow stops and reports a FAIL, and `inventory.json` stays as it was (score.py and the next Prepare read it).
6. **Listen** (low effort). It runs `inv_listen.py` and returns its last line.

**Return value.** `{count, check: SUMMARY, uncertain, listen: [Q lines], reviews: n}`.

**`inventory_guide.md` outline.** All of it is generic, and it has no song examples with bars or instruments.
1. What the inventory is for, and what counts as one instrument (one player or part, not one stem).
2. Reading the sheet: each column, and what its typical artefacts look like (separation leakage, stems that hold
   several instruments, vocal bleed, reverb tails).
3. Evidence rule: at least two independent kinds of evidence of what the instrument is. One kind is a tag (PANNs or
   PE-A); the other is a note or signal measure that fits it (MuScriptor labels that change with the section, range,
   polyphony, stereo or cross measures). Level and activity, and a run with one label for the whole song, are not.
4. Stereo: low `lr_wave` with high `lr_chroma` means one wide instrument. Low on both means two instruments. Both high
   means one centred instrument. Choose the `split_by_bars` kind per range of bars.
5. Across stems: high cross chroma or onset correlation between stems means one instrument; use `share: also`.
6. Naming: choose from the vocabulary; use `confusable` groups; use `unlisted` with `nearest`; never invent a name.
7. Confidence and listen questions: when choosing between two confusable entries, use medium and ask a listen
   question. A name that only PE-A supports (a traditional instrument above all) is not a track but an `uncertain`
   entry. What cannot be told goes into `uncertain`.
8. Residue and absent: what counts as leakage, and when an instrument is "not in the song".
9. Ids, aliases, `prev.json`, `heard`, and "## 配器" precedence.
10. How to fix inv_check reports.

## 9. Integration (done later, by one agent)

**`pipeline/run.py`.**
- Insert `"inv_tags", "inv_measure"` into `STEPS` right after `"multi_inst"`.
- Their code blocks run after the MuScriptor pool has finished and before `piano`, because `inv_measure` reads the stem
  runs.
- `inv_tags` runs `sh([ROOT/".venv-tag/bin/python", ROOT/"tools/inv_tags.py", W], logs/"inv_tags.log", gpu=True)`,
  with output `[W/"inventory/tags.npz"]`, and `fatal=False`. A failure prints that PANNs and PE-A are "未用" and the
  pipeline continues.
- `inv_measure` runs `.venv-mir`, with output `[W/"inventory/measure.json"]`.
- Add a probe for the piano stem: `muscriptor("inv_tags", sw["piano"], W/"notes/probe_piano_muscriptor.mid")` when
  `rel_db > PIANO_MIN_DB`. It must not be named `stem_piano_*`, because `build_parts` would read that file.
- Add the option `--until inv`, which stops after `inv_measure`.
- Nothing else in run.py changes. The pipeline does not wait for the workflow.

**`pipeline/score.py`** changes in display only, and nothing changes when there is no `inventory.json`. With one:
- **Header.** Insert these lines after the existing `#` lines:
  ```
  # inventory: <count> instruments + vocals (inventory.json; measure ok|STALE)
  #   <id> <vocab> <src ch>[, ...] b<ranges> <confidence>
  #   parts -> inventory: other_L, other_R -> organ; guitar_L -> guitar_L; ...   unmapped: <parts>
  # marks: '!' = notes in a bar where the inventory says this instrument is silent (leak?);
  #        '~' = the inventory says it plays here but the part has no notes (missed?)
  ```
- **Mapping parts to tracks.** `instruments.track_parts(inv, parts)` maps each part to tracks:
  - `vocal` and `backing vocal` map to nothing.
  - Otherwise, use the tracks whose `aliases` contain the part name.
  - If there are none, map by source. `drums` maps to stem `drums`. For any other part, take its base name (the part
    name without `_L` or `_R`); the stem is that base when the base is `guitar`, `bass` or `piano`, and `other`
    otherwise. The channel is the suffix, or `LR` when there is none. The candidates are the tracks with an overlapping
    source (`LR` overlaps everything). If any candidate lists the part's base label in its `muscriptor`, keep only
    those candidates.
- **Bar lines.** In each bar line `"  {name:10} {txt}"`, the first character becomes `!` when the part has notes in the
  bar but none of its mapped tracks plays in that bar.
- **Missed bars.** When a mapped track plays in the bar and the part has none of its notes there, add the line
  `"~ {name:10} (no notes; inventory: <id>)"`.
- **score.json** gets `"inventory": <inventory.json verbatim>`.
- The parts, the MIDI files and `stats` stay unchanged.

**Docs.**
- `docs/TRANSCRIPTION.md` gets "第 1.5 步".
- `docs/MODELS.md` gets these entries:
  - PANNs: code MIT. The licence of the Zenodo weights must be verified and written down.
  - PE-A-Frame: the licence must be read from its model card or repo and flagged if it is non-commercial.
  - Essentia and MAEST are not used, because they are CC BY-NC-SA.
