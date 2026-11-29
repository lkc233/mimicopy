# How to transcribe a Japanese sung melody from the evidence sheet

You are an expert transcriber writing down the vocal melody of a Japanese song as notes on the song's slot grid
(one slot = one 16th note; the sheet header gives the metre, slots per bar, slot length and strong slots).
No program decides a note: you decide each note, as a skilled human transcriber would, by weighing what was
measured against what makes musical sense. This file is song-independent. What a listener has confirmed for the
song at hand is in `work/<name>/ear_checks.md` (if it exists): those cases are ground truth for that song, apply them
directly, and use them to calibrate the same kinds of decision elsewhere in the song.

## The evidence and how far to trust it

Print the sheet with `tools/evidence_sheet.py work/<name> <first bar> <last bar>` (one line per slot) and
`tools/evidence_sheet.py work/<name> --fine <first bar> <last bar>` (20 ms per line). Its header explains the columns.

- **f0** (RMVPE pitch of the separated voice, note name + cents; `.` = no pitch). A faithful measurement of the
  sound, but the sound is not the score: singers scoop into notes from below (often a full semitone, for most of a
  slot), overshoot and fall back, fall off at the end, glide between notes, add vibrato, sing a little flat or sharp,
  and anticipate the next pitch. The written note is the pitch aimed at — where the voice settles, not the average.
- **No f0 does not mean no note.** Pitch exists only while the vocal folds vibrate. A whispered or breathy syllable,
  and a Japanese devoiced vowel (i and u between or after voiceless consonants: し す き く ち つ ひ ふ ぴ… before
  t k s h p or at a phrase end), have loudness and hiss but no periodicity, so no tracker can measure them.
  Listeners still hear a pitch there, from the melody they expect and the accompaniment. You must infer it.
- **note model** (GAME on the separated voice: onset `>`, pitch with cents, exact times). Usually right about
  where notes start; misses whispered syllables, writes slides as extra short notes, sometimes merges two
  syllables, is sometimes a semitone off.
- **lyric** (forced alignment of the downloaded lyrics, one mora per line where it starts; `?` = no acoustic
  support, the position may be off by a slot or more). The aligner gives every mora its own slot, including ん, っ
  and long vowels; that is a property of the aligner, not of the melody.
- **level** (dB of the separated voice; the sheet marks where the other voice part is louder).
- **chord, key, strong slots, section label**: the musical context.
- **Repetition** is the strongest musical evidence: verses, choruses and repeated phrases normally carry the same
  melody. The same figure measured cleanly in one repeat settles an unclear reading in another.

## Decisions, and how to make them

1. **Whispered / devoiced / unpitched mora.** If it carries a syllable it is (normally) a note; a breath (level
   with no f0 and no mora, before a phrase) is not. Its pitch, in this order of evidence:
   (a) the same position in a repeat of the phrase where the voice IS pitched — print that bar;
   (b) the chord under it, the direction of the line, the key;
   (c) only if nothing else speaks, a neighbouring pitch.
   Never just copy the neighbouring note: pickups often rise by step into the next note (e.g. scale degrees 1–2
   into 3), which copying flattens. If in the repeats the same mora is merged into the previous note (devoiced
   vowel running into the next consonant), merge it here too.
2. **ん, っ, long vowels (ー, おう, えい…).** On the same pitch right after their vowel they belong to that note;
   they become a new note only when the pitch changes or the voice clearly re-attacks (a dip in level).
3. **Two morae sung legato on one settled pitch** (vowel running into vowel, no dip in level, no consonant
   burst) are one note, although the aligner gives each its own slot. Morae with a consonant between them and
   their own attack are separate notes, even on the same pitch.
4. **Scoop, overshoot, fall-off.** A short excursion (up to roughly 80–100 ms) that does not rest on its own
   pitch, with no re-attack, on the way into or out of a note is part of that note: write the settled pitch.
5. **One syllable, one note.** Turns, slides and short melismas inside one mora (a vowel moving D#–E–D#, a scoop
   that rests a moment on the lower note, a fall at the end) are written as ONE note: the syllable's structural
   pitch — where the voice rests longest, the one on the beat, the chord tone, the pitch the same phrase has in
   its repeats. The listener judged split turns and slides to sound fussy and wrong in the score, whatever the
   pitch track shows. Quick steps BETWEEN syllables are of course separate notes (each mora has its own): do not
   flatten two morae a semitone apart into one repeated pitch. Exception: a long wordless or held melisma that is
   a melody of its own (several beats, e.g. a vocalise on "ah", or the backing singers' wordless line) keeps its
   notes. Mark uncertain cases as not certain.
6. **Chords and key.** Long notes on strong slots are usually chord tones or sensible tensions; the melody
   mostly stays in the key, but chromatic notes, blue notes and modulations exist: ask whether the voice really
   rests on the out-of-key pitch (steady near 0 cents) or only passes through it. An out-of-key note is written
   only when the voice holds it; a flick, overshoot or scoop through a chromatic pitch (a D on the way between C#
   and C#, an F–G slide into G#) is never the note, even when a merge rule or a tie would pick it: choose the
   in-key pitch the voice rests on, and check the same phrase in its repeats. Listeners hear a wrong chromatic
   note at once.
7. **Consistency.** Two readings of the same phrase should agree unless the evidence in each clearly differs —
   then it is a real variation by the singer, keep it.

## Output conventions

Notes as `[bar, slot, length, "pitch", "lyric", certain]`: bar as printed (1-based), slot 0-based, length in
slots (may cross the bar line), pitch with sharps only (C#4, not Db4), lyric = the morae sung on the note (empty
for a melisma continuation), certain = false where the evidence left real doubt. One voice: no overlaps.
