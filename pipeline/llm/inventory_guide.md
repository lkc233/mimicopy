# Deciding the instrumentation inventory of a song from measurements

This file is song-independent: no rule here is about a particular song, bar or instrument choice. Song-specific
confirmed cases go in `work/<name>/ear_checks.md` (section "## 配器"). The binding file formats are in
`docs/INVENTORY.md` (sections 0 and 5); this guide says how to judge.

Nobody in this workflow can hear. Programs measured the audio and print the evidence; you decide from those numbers,
from what the tags and the note model say, and from what you know about how bands and arrangements are built. When
the numbers do not decide a question, you say so (a `listen` question or an `uncertain` entry). You never fill a gap
with a guess that looks like a fact.

## 1. What the inventory is, and what one instrument is

The inventory answers: how many instruments play in this song, which ones, from which stem and channel the transcriber
should take each one, and in which bars each plays. Every later step (parts, transcription, rendering, arrangements)
will start from it, so a wrong or missing instrument there becomes a wrong or missing part everywhere.

One instrument = one player or one recorded part (a keyboard line, a double-tracked guitar on one side, a string
section playing as one block). It is NOT one stem: the separator cuts the mix into six stems (vocals drums bass guitar
piano other) by timbre class, so
- one stem can hold several instruments (above all `other`: synths, strings, organ, winds, traditional instruments;
  `guitar`: a rhythm guitar and a lead or arpeggio guitar; two guitars panned left and right);
- one instrument can be spread over several stems (a keyboard split between two stems, a
  clean guitar partly in `piano`, a synth bass partly in `bass` and `other`);
- a stem can hold almost nothing but leakage from the others.

The sung parts (lead, backing, choir-like vocal pads produced by the singers) are listed in `vocals`, not as tracks.
A choir or vocal sample that is part of the arrangement and not sung by the singers is a track (`choir`).
Drums: the kit is one track (`drum_kit` or `drum_machine`); separate percussion (shaker, tambourine, taiko...) is its
own track only when its evidence stands apart from the kit.

## 2. Reading the sheet

Print it with `tools/inv_sheet.py work/<name>` (one block per section; the header gives the sections `s<i>`), the
cross table with `--cross`, one source bar by bar with `--src <id> --bars a b`, and every source with `--all`.
Sources: `mix`, `inst` (the mix without vocals), the six stems, and `<stem>.L` / `<stem>.R` (the two channels of a
stereo stem). Levels are dB relative to the mean power of the whole mix.

- **dB / pk / act.** Mean level, level of the loudest 10 % of frames, share of frames above -40 dB. `pk` finds an
  instrument that plays only part of a section (an intro fill, a hit, a short solo); `act` says whether it plays
  throughout. A stem far below the others (pk < -40) is empty or leakage. A stem that rises and falls with another
  stem, 15-30 dB below it, is that other stem leaking.
- **lrW / lrC / pan / side** (stereo stems). lrW: correlation of the two channels' waveforms; lrC: correlation of
  their chroma (which pitch classes sound); pan: dB louder on the left (+) or right (-); side: level of L-R. See 4.
- **PANNs** (top labels with mean probability). A general audio tagger, run on every source. `Music` and `Musical
  instrument` are never listed (they are on almost every frame). Generic labels (`Keyboard (musical)`, `Plucked string
  instrument`, ...) are family hints, not instrument names. On a separated stem the tagger hears separation artefacts: probabilities are lower than on clean recordings,
  and a stem often keeps a little of the label of the instrument that dominates the mix. What matters is a label that
  is clearly stronger on this source than on the others, and stable over the sections where the source is loud.
- **PE-A(z)** (when not "未用"). Audio-text similarity to each vocabulary key's prompts, z-scored across the keys
  within this source: the keys the source resembles most, a zero-shot guess. z = 3 means far above this source's
  other keys. It always names some key, also for a source that holds none of them, and a neighbour in sound (a plucked
  or bowed traditional instrument for a harp-like or bright keyboard, a drum for a kit) scores close to the right one.
  It never proves on its own that an instrument exists (see 3 and 7). It is the only tag that knows traditional
  instruments.
- **MuScriptor** (label shares of the note model's run on this source). The note model also guesses the instrument
  of each note; the guess follows the timbre class and is often wrong between neighbours (organ / synth_pad /
  electric_piano; synth_lead for almost any bright sustained sound; acoustic_guitar for any plucked string). A share
  over few notes is weak (`mus_n`, `--full`). The mix and inst runs see everything; the stem runs see their stem only.
  A stem or channel run usually gives ONE label to the whole song: the sheet prints it as `=<label> (n)` and lists
  those runs in its header. Such a label is the stem's timbre class, the same in every section; it does not show what
  plays in a section, does not separate two instruments in the stem, and is not per-section evidence. Only a run whose
  labels change (shares printed in %) says something per section; the note count `n` and the range / polyphony of a
  run still do.
- **range / poly** (`--full`). Pitch range of the run's notes and how many sound at once. A range far outside an
  instrument's range, or a polyphony above its `max_poly`, argues against it or for two instruments.
- **cross.** Between two stems (the best stem/channel combination), over the bars of the section where both sound:
  correlation of chroma (`c`), onsets (`o`) and level envelope (`e`), the level of the second minus the first (`d`, dB)
  and the number of bars (`n`). See 5 and 8. The L ~ R of one stem is lrW / lrC, not cross.

Typical artefacts: vocal bleed (a stem follows the lead vocal: its level peaks with the sung phrases, the mix/inst
runs label `voice`, PANNs on it says `Singing`); reverb and delay tails (low `act`, level falling after the source
instrument stops, no own onsets); kick and bass thumps in other stems (onset correlation with `drums` or `bass`, low
pitch, no chroma of their own); a stem that holds the sum of everything it could not assign (low, diffuse, tags
spread over many labels).

## 3. Evidence rule: two independent kinds

An instrument enters the inventory only with at least two independent kinds of evidence of WHAT it is, over the
same bars:
1. a **tag**: PANNs or PE-A points to it (or to its family, for an entry whose PANNs list is empty);
2. a **note or signal measure that fits this instrument and not its neighbours**: MuScriptor labels that change with
   the section and name it (not a `=<label>` run), a range or polyphony inside its `range` / `max_poly` and outside the
   alternatives', the stereo measures (lrW / lrC / pan of a channel of its own), a cross correlation with another
   source that holds it.

Level and activity are not evidence of identity: they show that the source sounds, not what sounds (every loud stem
has them). Two tags are one kind (PANNs + PE-A agreeing is still one kind); a `=<label>` run label is the stem's class
and does not count as the second kind for a name inside that class. With one kind only: no track; write an `uncertain`
entry, or, when the source must be claimed, a track named by its family's ordinary entry with `confidence: low` and a
`listen` question naming the alternative. Write the evidence in `why` with column names and values, so that a reader
can find them in the sheet (e.g. `s3 other.R pk -12 act .9; PANNs <label> .31 (others < .1); MuScriptor <label> 70%
of 120, range 48-84`).

## 4. Stereo: one wide instrument, two instruments, or one centred

For every stereo stem that a track claims, judge per range of bars which kind holds, and write it in
`sources.<stem>.split_by_bars`:
- `lrW` low and `lrC` high: the same notes on both sides but different waveforms: one instrument recorded or
  processed wide (stereo keys, chorus, reverb, a section). Kind `stereo_one`; one track with `ch: LR`, `stereo: wide`.
- `lrW` low and `lrC` low (and usually `|pan|` or `side` large; different PANNs labels, or MuScriptor shares that
  differ, on `.L` and `.R` — a `=<label>` run on both channels says nothing either way): two instruments, one per side. Kind `two`; two tracks (`ch: L` and `ch: R`, `stereo: left|right`, `pair` pointing
  at each other). A double-tracked part (the same guitar part played twice, one take per side) is also `two`: the
  players are separate parts even when the chords agree; the chroma is then high but the onsets differ, so look at
  bar-by-bar view (`--src <stem>.L` / `.R`: onsets of one side in bars where the other rests).
- both high: one centred instrument. Kind `one`, `stereo: center`.
- several instruments that the channels do not separate (both sides hold the same mixture): kind `mixed`, and the
  tracks share the source with `ch: LR`; say in `why` of each what tells it from the other track (name its id;
  register / range, tags, MuScriptor shares that change), or inv_check warns `twoinone`.
- PE-A naming a different key on `.L` than on `.R` is not by itself two instruments: decide the kind from lrW / lrC,
  pan and the bar-by-bar view first, and name each side by the evidence of 3.

The kind may change within the song (one guitar in the verse, two in the chorus): split the ranges. Judge from the
section rows first, then confirm the boundaries with `--src <stem>.L` / `.R` bar by bar. As rough orientation only
(not a rule): a lrW above about .9 is close to mono, a lrC above about .8 means the same pitch classes; always compare
with the song's other stems and sections rather than with a fixed number.

## 5. Across stems: one instrument in two stems

Read cross relative to the song: compare a pair with the song's other pairs and sections, not with a fixed number.
Instruments that play together share harmony (moderate chroma) and stops and hits (envelope) without being one
instrument, so one high value alone means little.
- **One instrument cut in two by the separator**: chroma AND onset AND envelope stand out from the song's other pairs
  in the same bars, at levels within some 10 dB of each other (`d`), and the tags agree: make one track whose main
  source is the louder stem in those bars, and add the other as a source with `share: "also"`. Do not make two
  tracks of one instrument.
- **Leakage**: envelope and onset high while the second source is far below (`d` about -15 dB or less): residue
  (see 8), not an instrument.
- Correlation with `vocals` means bleed (see 8), not a doubled instrument, unless the source is loud on its own in
  bars where the singer rests.
- A doubling in unison by two different instruments (a guitar doubling a synth riff) also correlates: tell it from a
  split by the tags, which then differ.

## 6. Naming

Choose `vocab` from `pipeline/inventory_vocab.json` only; `name` is that entry's `zh`, `muscriptor` starts from the
entry's `muscriptor` list (add the neighbour labels the runs actually use for this source, all from the MT3 groups),
`role` from the role list (`role_hint` is the usual one). When two entries are easy to confuse (same `confusable`
group), choose by the evidence that differs between them, and when nothing does, see 7. When nothing in the vocabulary
fits, write `vocab: "unlisted"`, `nearest: <closest key>`, a descriptive Chinese `name`, and `confidence` at most
medium. Never invent a key. Ids: the vocab key (for unlisted: the nearest key), plus `_L` / `_R` for a left/right
pair, `_2`, `_3` for further instruments of the same kind.

## 7. Confidence, listen questions, uncertain

- `high`: two kinds of evidence agree, no confusable neighbour fits as well, the bars are clear.
- `medium`: the instrument is surely there but the choice between confusable entries (or the bars where it enters)
  is not decided by the numbers. Write a `listen` question naming the alternatives and where to hear them.
- `low`: the source surely holds an instrument, but only one kind of evidence names it (see 3). Always a `listen`
  question. A name that rests on PE-A alone (or PE-A plus level) is never a track: an instrument of its own (a
  traditional one above all, which the other tags and the note model do not know) needs a second kind; otherwise it is
  an `uncertain` entry (`b<a>-<b> <source>：PE-A 像<乙>，没有第二种证据`), and the source is claimed by the track the
  other evidence supports. The count `本曲 N 件乐器` must not grow on one tag.
- What cannot be told at all (is there a second keyboard under the strings? is this a sample or a real choir?) goes
  into `uncertain`, in Chinese, with the bars. Do not turn it into a track.

`listen` questions, residue `what` and `uncertain` entries are in Chinese (they are printed in `inventory.txt` for
people); each `listen` question names the alternatives and the bars, e.g. `b<a>-<b> <stem> 右声道：<甲>还是<乙>？`.

## 8. Residue and absent

- **Residue** (`residue`): a source that is loud enough to need a claim but holds no instrument of its own in those
  bars: vocal bleed, another stem's leakage, reverb tails, drum thumps. Signs: it follows another source (cross
  correlation, the same onsets) 15 dB or more below it; its tags are those of the other source; its MuScriptor labels
  are those of the other source or `voice`; it disappears where the other source rests. Write `what` in Chinese
  (`人声串音`, `鼓串音`, `混响尾音`, ...).
- **Absent** (`absent`): an instrument a reader might expect (the stem exists, or a run labels it) that does not play:
  e.g. the piano stem is everywhere below -40 dB peak, or a run's label is explained by a neighbour. Say why.
- Every non-mix source that is loud and active in a section (pk > -40 and act > .5) must be claimed there by a track
  or residue entry (the `cover` check). Claim it honestly: residue when it is leakage, a track when it plays.

## 9. Ids, aliases, prev.json, heard, and "## 配器"

- "## 配器" lines in `ear_checks.md` and tracks with `heard: true` (in `inventory/prev.json`) were confirmed by a
  listener: they are ground truth. Satisfy every line; copy heard tracks exactly (only `aliases` may grow); never edit
  `ear_checks.md`. When the measurements seem to contradict them, follow them and mention it in `why`.
- An id in `prev.json` is never renamed: keep it, or, if the track is merged into another, put the old id into the
  surviving track's `aliases`.
- `aliases` lists the existing part names this track continues (`<stem>`, `<stem>_L`, `<stem>_R`, as in
  `score/score.txt` and the `notes/<alias>_llm` directories), so that existing transcriptions stay attached. One part
  name may appear in several tracks' aliases only when that part really holds several of them.
- Nothing waits for a listener: write the inventory as well as the evidence allows, and leave the questions.

## 10. Fixing inv_check reports

Run `tools/inv_check.py work/<name> [file]`; it prints `ERR <code> <where>: ...` / `WARN ...` and a SUMMARY.
- `format`: fix the JSON to the schema (`docs/INVENTORY.md` section 5): `count` = number of tracks; `bars` = the union
  of the sources' bars; `nearest` with unlisted; `listen` when confidence is not high; ranges sorted, inside 1..nb.
- `vocab`: a vocab key or MT3 group name is misspelled or invented: take it from the vocabulary.
- `pair`: both tracks of a pair must point at each other.
- `cover`: a loud active source in a section has no claim. Look at it (`--src`) and add the track, extend a track's
  bars, or add a residue entry. Do not claim it with a track it does not hold just to silence the check.
- `gap` (WARN): loud bars of a source that no claim covers (cover only needs one bar per section): a track stops too
  early or starts too late, or an instrument plays a few bars only. Correct the bars, or claim them.
- `kind` (WARN): `split_by_bars` disagrees with the tracks (`two` needs an L track and an R track, `stereo_one` / `one`
  tracks with both channels, `mixed` two tracks or more), a track's `stereo` with its channel, or the kind with the
  measured lrW / lrC. Fix the kind or the tracks, or say in `why` why the measures mislead there.
- `ear` / `heard` / `ids`: you departed from the listener or renamed an id: restore it.
- `stale` (WARN): the measurement changed after `measure_sha` was written: set it to the current sha and recheck the
  evidence. `quiet` (WARN): a track plays where its main source is below -50 dB: correct its bars or its main source.
  `twoinone` (WARN): two tracks share a channel in bars that `split_by_bars` does not call `mixed` (fix the kind), or
  neither `why` names the other: write in both `why` what separates them. `stale` also fires when a note-model run
  changed since the measurement: then the measurement must be redone (`tools/inv_measure.py`) before the inventory.
