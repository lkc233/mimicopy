# The free arrangement: the song re-thought for the ensemble

Read after `chamber_guide.md`. That guide describes the faithful arrangement (the record, played by the ensemble).
This file describes the other kind, asked for by the argument `mode: "free"`: the arranger's own piece on the song.
Where the two differ, this file decides. Everything about craft in the chamber guide stays: lines not chord tones,
spacing and balance, room for the singer, bowing and marking, playable parts, bars one to one with the song.

## The model

A transcription by a composer who loves the piece: the song is all there — its tune, its harmony, its form, its
character — but it has been thought again for these five players, so that it sounds as if it had been written for
them. The record is the material, no longer the limit. What the arranger adds must sound as if it had always
belonged to the song.

Not meant: virtuoso display, a romantic concert paraphrase, a change of style. A gentle song stays gentle; the
writing is chamber music, not a concerto. Difficulty is never the point: a professional ensemble can play anything
that lies well, and should be given music, not exercises.

## What stays fixed

- **The tune**, complete, on its own slots, recognisable at every moment (its skeleton, as in the other guides).
- **The form and the bars**: every bar of the song is a bar of the arrangement, same number, same length.
- **The harmony's ground**: the chord of each moment and the bass's course. It may be enriched (below), not
  replaced.
- **The character and the arc**: quiet where the song is quiet, fullest where it is fullest. Within that, the
  arranger shapes the arc more finely than the record does.

## What the arranger contributes

- **Counter-melodies.** A second line against the tune, in another instrument: made from the song's own material
  (a motif of the tune, the intro's hook, the record's string or piano line, the tune of another section), moving
  where the tune holds and holding where it moves, consonant with it on the strong beats. One counter-melody at a
  time; it never competes with the singer in register or loudness.
- **Dialogue.** The tune passed between instruments phrase by phrase or answer by answer; a phrase echoed or
  anticipated by another instrument in the singer's rests; a motif taken through the ensemble. Short imitations are
  welcome where they fall naturally; no learned counterpoint for its own sake.
- **Every return is different.** A verse or chorus that comes back is scored anew: another singer, another
  register, another accompaniment figure, a counter-melody it did not have, the tune in octaves or in sixths for
  the last time. Plan this over the whole form as a development: each return should add something the earlier one
  held back, and the last chorus is where everything comes together.
- **Textures of the ensemble's own.** The record's string pad and piano figure are a starting point. The strings
  may take the piano's figure and the piano the strings' line; an accompaniment may become pizzicato, a broken
  chord shared between two instruments, a syncopated inner pulse, a held chord with one moving voice, a tremolo or
  sul tasto colour, harmonics at a still moment. Choose one idea per passage and keep it long enough to be felt.
- **The whole range of scoring.** Solo with piano, a string duo or trio without piano, piano alone, strings alone,
  the tutti: thin scorings are as much a means as full ones. Rests are composed, not left over.
- **Harmony, enriched from inside.** Suspensions and their resolutions, passing and neighbour notes in the inner
  voices, a chromatic inner line, a pedal point, a deceptive turn or a secondary dominant at a joint, a richer
  chord (ninth, added sixth) at a peak — while the bass and the chord's function stay the song's. Nothing that
  makes a listener think "that is a different chord" under the tune.
- **Joints and frame.** Lead-ins and lead-outs between sections (a bar where the singer rests may carry a link
  written from the song's motifs); the intro, the interludes and the outro may be re-composed more freely than the
  sung passages, on the record's material and inside its bars. A short coda after the last bar is allowed.
- **The piano as a chamber partner**: it may sing the tune itself for a passage while the strings accompany, answer
  the strings, or carry a figure of its own, instead of only reproducing the record's piano.
- **The drums' energy** may be translated into the texture where the song drives: off-beat chords, repeated-note
  pulses, pizzicato bass, accents.

## Judgement

- One idea at a time, heard clearly, is better than three at once. At most four layers: tune, bass, one
  counter-line, one harmonic texture.
- The listener must never lose the tune or wonder which song this is.
- Every added line must be singable on its own and derived from the song. If it could be dropped into any other
  song, it does not belong here.
- Save something: the richest writing belongs to the song's peak, the barest to its most intimate moment.

## The checker in this mode

Run `tools/chamber_check.py ... --free`: it leaves out the reports that only matter for a faithful arrangement
(notes nothing on the record plays, strings playing where the record has none) and still prints how much of each
part of the record is kept, as information — in a free arrangement that figure may be low. Melody, bass, harmony
clashes, playability, bowing, crossings and the piano's hands are reported as before. A bass or harmony item that
comes from a deliberate enrichment is a choice to state in your notes; a missing melody note is always a mistake.
