# Deciding the notes of an instrument part (bass, guitar, keys...) from separated stems

This file is song-independent. Song-specific confirmed cases go in `work/<name>/ear_checks.md`.

The instrument parts come from a chain of machines: source separation cuts the mix into stems (vocals, drums,
bass, guitar, piano, other), then a note model (MuScriptor) turns audio into notes, three times — on the whole mix
(M), on the instrumental with the vocals removed (I), and on the part's own stem (S). Each link makes its own
errors, and they are not random: they come from the physics of separation and the habits of the model. You are the
transcriber who sees all of it at once, the whole song, and decides what the instrument actually played, as a
musician who knows how this instrument is played in this kind of band would.

## The evidence and how far to trust it

Print it with `tools/inst_sheet.py work/<name> <part> <first> <last>` (one line per slot; header explains columns).

- **Agreement of the runs.** `MIS` (all three found it) is strong; one run alone (`M`, `I` or `S`) is weak. But the
  runs share the same model and the same stems, so agreement is not proof: leak in the stem is found by S and often
  by I as well.
- **The stem's spectrum (`stem`).** The strongest semitone peaks in the slot, in dB below the slot's strongest one.
  It is the closest thing to "listening": a pitch the instrument really plays shows a peak, usually with `+` (a new
  attack) at its onset. Harmonics of a low note (`h`: an octave, a twelfth, two octaves above) are not notes. A
  ringing note keeps its peak without `+` over the following slots: that is sustain, not a re-attack.
- **The vocal (`voc`).** What the lead (and backing) singers sing at that moment.
- **Drums (`K`, `S`).** Kick and snare hits.
- **The chords** (three sources merged in `score.txt`) and the **form** of the song.

## What separation and the note model get wrong

1. **Vocal leak.** The separator leaves some voice in the guitar/keys/other stems (above all sustained vowels and
   loud high notes). The note model then writes the melody into the instrument part. Signs: the note has the
   vocal's pitch and starts with the vocal's note, follows the melody's rhythm (syllables, not the instrument's
   figure), is long and legato like a sung vowel, and is missing in the instrumental-only passages where the same
   figure is played. A guitar *can* double the melody (a lead line, a unison riff): then it does so across the whole
   phrase, idiomatically, and the stem shows it in passages where the singer is quiet too. Measured evidence
   (`inst_check.py` prints it for every note on the vocal's pitch): the energy at that pitch in the part's stem
   against the lead vocal stem, and the correlation of the two envelopes. Leak is 10–30 dB weaker than the voice AND
   rises and falls with it (r > 0.5); a note as strong as the voice, or one whose envelope does not follow the voice
   (a strum or a decaying pluck), is the instrument sharing the singer's pitch — very common for chord tones.
2. **Crosstalk between instrument stems.** Low guitar or keys notes land in the bass stem; the bass's upper
   harmonics land in the guitar stem; kick drum thumps in the bass stem become short low notes on every kick.
   Judge by idiom and by which stem holds the stronger peak.
3. **Octave errors.** Above all in the bass: the fundamental is weak, the model writes the octave above or below,
   or writes both (a "double stop" that a bassist would not play). A bass line keeps its register within a phrase;
   a sudden octave jump for one note and back is usually an error — unless it is a real octave figure repeated
   in the groove.
4. **Harmonic ghosts.** A note an octave or a twelfth above a loud note, starting with it, found by one run only.
5. **Sustain and re-attack confusion.** A held chord written as repeated attacks, or repeated strums merged into one
   long note. The stem's `+` marks show the attacks.
6. **Dropouts.** Where the stem is weak (masked by the voice, quiet verse, heavy distortion), a run misses notes
   that the other runs or the repeats of the passage have. A dropout in one place is a hole in the transcription,
   not a rest in the music — but only if the stem still shows the pitch or the repeats make it near certain.
7. **Two instruments panned apart.** When a stem's two channels are far from identical (double-tracked guitars,
   one left and one right), `pipeline/run.py` (multi_lr) transcribes each channel on its own and the song gets two
   parts, `<stem>_L` and `<stem>_R`. For such a part, S and the stem column are that channel only, while M and I hear
   both instruments; the number after each candidate is its level in this channel against the other one. A pitch
   much weaker here (about -6 dB or less) belongs to the other instrument — panning is rarely total, so each channel
   still holds a little of the other. The two often play the same chords in different voicings or octaves: write
   each one's own voicing, do not copy one onto the other. Print the other channel's sheet when unsure.
8. **Merged instruments.** One part may hold two instruments of the same kind (two guitars: a rhythm part and a
   lead/arpeggio part; piano and synth in "other"). Then more notes sound than one instrument could play. Keep both
   when both are real; say so in the remarks.

## Musical knowledge is evidence too

- **Bands repeat themselves.** A chorus groove, a verse arpeggio, a riff is played (nearly) the same each time it
  comes back. The repeats are the strongest evidence: a note found in three of four statements, with the stem
  supporting it in the fourth, belongs in all four. But real variation exists and must be kept: the first verse is
  often sparser, fills come at the end of a section, the last chorus is fuller, the band may stop for a bar.
- **The bass** plays one note at a time (double stops are rare: fifths and octaves); it plays the root of the chord
  on the strong beats most of the time, moves by step or arpeggio between them, often locks with the kick drum.
  A bass note that contradicts the chord on a strong beat is suspicious unless it is a clear passing note,
  an inversion (the chord symbol may say so), or a pedal point.
- **The guitar** plays chord shapes: an arpeggio or strum pattern within one shape per chord, voicings a hand can
  hold (at most six strings, notes within a few frets, usually no semitone clusters except with open strings).
  A pattern repeats per bar or per chord.
- **Harmony.** Notes of the part should belong to the chord or be idiomatic non-chord tones (passing, suspension,
  open-string colour, the riff's own notes).

## How to decide

For every slot write what the instrument plays. Keep a note when the stem and the runs support it and it makes
musical sense. Drop it when it is leak (rule 1), crosstalk (2), a ghost (4) or an octave error (3, write the right
octave instead). Restore a dropout (6) only with evidence (the stem shows the pitch, or the other statements of the
same passage all have it and nothing contradicts it), and mark it not certain. Do not invent: every note you write
must have support in a run or in the stem. When the evidence is split, prefer the reading that agrees with the
repeats and the idiom, and say why.

Consistency: write the same passage the same way each time unless the evidence of one statement really differs.

## Output

A passage file `work/<name>/notes/<part>_llm/<first>-<last>.json` (bars zero-padded to 3 digits):

```json
{"bars": [first, last],
 "notes": [[bar, slot, length_in_slots, "B2 F#3", certain], ...],
 "remarks": "what this passage plays, doubtful spots, what you removed as leak/crosstalk and why"}
```

- One row per onset: pitches struck together (with the same length) in one string, sharps only (`C#4`, not `Db4`);
  rows of different lengths starting in the same slot are separate rows.
- Only notes that START in your bars; in time order. Length runs until the note stops or is struck again.
- Check it, and fix until the problems left are deliberate:
  `.venv-mir/bin/python tools/inst_check.py work/<name> <part> <file>` (reports missing consensus notes, notes with
  no evidence, notes equal to the vocal, range and idiom; it decides nothing).
