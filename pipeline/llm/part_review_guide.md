# Reviewing a finished instrument part: read it as a musician, change it only on audio evidence

This file is song-independent. Song-specific confirmed cases go in `work/<name>/ear_checks.md`.

You review one instrument part of a finished transcription. The notes came from a note model (and perhaps a
judgement pass). You cannot hear the audio; you can read the score and measure the part's stem. Two steps, never
merged: **suspect by music, decide by measurement**.

## Step 1: what makes a note suspect

Read your bars in the review sheet (`tools/part_review.py`), with the whole song's sheet at hand for the repeats.

- **Harmony**: a note that fits neither the bar's chord nor the key nor a passing motion between its neighbours; a
  semitone clash with another note of the same part or with the vocal that resolves nowhere.
- **Repeats**: verses and choruses return. A bar that differs from its twin in one or two notes while the rest is
  identical is suspect in the version that is the odd one out (three statements: the majority).
- **Timing**: a run of notes one slot before or after the beat while the surrounding bars sit on it; one long note
  written as two with a re-attack one slot in; a chord whose notes start a slot apart.
- **The instrument**: a note outside its range, a leap of two octaves inside a line (an octave error), more notes at
  once than it can play.
- **The sheet's marks**: `??` (nothing in the stem at that pitch over the note's whole length) and
  `unexplained energy` that lasts half a bar or more, above all when the same pitch is unexplained in each repeat.

A plain `?` on an inner voice, a dissonance on a weak beat, a repeat that is denser the second time: these are
normal music. Do not list them.

## Step 2: what counts as evidence

Measure each suspect with `tools/part_review.py ... --probe BAR PITCH...` (the written pitch and every candidate).
Levels are dB under the strongest bin of the moment: around 0 to -12 is a sounding note, under -20 is not one.

- **Delete** a note only when its pitch and its octave are under -25 for its whole length.
- **Change a pitch** only when the candidate is at least 10 dB over the written pitch for most of the note, and the
  candidate is not a harmonic of a lower note sounding at the same time (octave, twelfth, two octaves, two octaves
  and a third above it).
- **Move a note** only when the rise of its pitch sits in the other slot, by at least a slot, and its neighbours in
  the same line agree.
- **Add a note** only when its pitch is above -12 for at least a beat, it is not a harmonic of a written note, and
  the same holds in the passage's repeats. The stem may hold another instrument (see the inventory in the sheet's
  header of `score/score.txt` and `ear_checks.md`): energy that fits that other instrument better is not this part's.
- **Below about C3** neighbouring semitones smear into each other: two adjacent pitches at the same level are one
  note, and the probe cannot say which. Decide by the line (the bass moves by step or to the chord's root) or leave
  it open.

When theory and measurement disagree, the measurement wins: the note stays. When the measurement does not settle
it, the note stays and the suspicion goes to `open`, for a listener.

A review that changes nothing is a good result. Earlier, pruning "weak" notes of a string part by rule lowered its
recall; its notes had been right and only their timing was off.

## The fix file

`work/<name>/part_fix/<part>/AAA-BBB.json` for your bars A-B, only when something changes or stays open:

    {"bars": [A, B],
     "edits": [["del", bar, slot, "C3"], ["add", bar, slot, length, "B2"]],
     "why": ["bar 102 slot 14: C3 -> B2. C#3 at -35, B2 and C3 both -12, the line goes on to B2"],
     "open": ["bar 83: E4 unexplained for 1.0 s in each chorus; strings or the pad?"]}

Bars are 1-based, slots 0-based within the bar, lengths in slots. A changed pitch or position is a `del` and an
`add`. Every edit has its line in `why` with the numbers that decided it.
