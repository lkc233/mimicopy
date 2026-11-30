# Arranging a song for violin and piano, in the song's own style

This file is song-independent. Read `pipeline/llm/piano_guide.md` too: everything it says holds here — the
recording is the model, the piano follows the record's instrumentation bar by bar (no bass before the bass enters,
thin where the band is thin), the record's own arc, no showpiece writing, the tune's skeleton, level, the left hand,
pianism and the LilyPond conventions. This file says only what changes when a violin joins the piano.

The song comes from the transcription (`work/<name>/score/`): `score/score.txt` is the source text. Bars of the
duo correspond ONE TO ONE to the bars of the song (same numbers, same metre, same length).

## The model: the record, with the singer replaced by a violin

Not a violin showpiece and not a concert transcription: the song as the listener knows it, where the violin takes
the singer's place and the piano takes the band's. Think of a good violin cover of the song, or an official
"violin and piano" sheet of it: a listener should hear the record, sung by a violin.

- **The violin is the singer.** It plays the lead vocal line where the voice sings, and only there — plus the
  record's own lead instrumental lines (below). It phrases and breathes where the singer does.
- **The piano is the band**, exactly as in piano_guide.md, except that it does not play the tune while the violin
  has it. The band's counter-lines, riffs, harmony-vocal lines and fills stay in the piano.
- **The arc is the record's arc.** The violin does not climb to the E string for a climax the record does not
  have, does not swap roles with the piano, and gets no more brilliant than the singer gets.

## The violin's part

- **The tune in the singer's register.** Play the vocal line at its sung pitch when it lies on the violin (G3 and
  above; most voices do, the tune mostly in D4–A5). A voice that goes below G3 (a low male voice) is played an
  octave higher — the whole song in that one octave, not only the low notes. Change octave only where the record
  does (a key change up, a chorus sung an octave higher); `duo_check.py` reports the octave the violin plays the
  tune at, and the bars where it differs.
- **The skeleton of the tune**, as for the piano: one structural pitch per syllable. The violin may keep a vocal
  slide or turn that is clearly part of the tune as the listener hums it (a short `\grace` note or a `\glissando`,
  rarely); scoops, semitone neighbours and intonation from the voice are left out.
- **Bowing like the singer: one syllable, one bow.** The singer articulates every syllable; the violin changes bow
  on every syllable. A slur joins only the notes sung on ONE syllable (a melisma, a turn on one vowel) — never the
  notes of two syllables, never across a rest or the singer's breath, never just to draw the phrase. A song sung one
  note per syllable has no slurs at all where the voice sings. Phrasing comes from the bow, the dynamics and the
  breaths: a breath (a short rest or a shortened note) where the singer breathes, long notes held and shaped
  (`\<` `\>`) as the singer holds them. Where the violin plays a lead line of the record (nobody sings), slur as
  that instrument phrases it, but not over a rest, not longer than one bow (about 3 seconds), and not over the same
  pitch struck again. `tools/duo_bowing.py` checks this (and `--fix` rewrites the slurs from the lyrics).
- **The last note of a phrase is held longer than it was sung**: to the next beat at least, a beat longer where the
  rest allows, leaving the breath before the next phrase; a sung length copied onto the violin stops dead and the
  phrase sounds cut off.
- **Where the voice rests**, the violin plays only what the record has as a *lead line* there: a guitar or synth
  solo, a lead melody in the intro or an interlude, a string line the listener follows. Otherwise it rests, and the
  piano plays the intro or the interlude as the band plays it. A piano riff of the record stays on the piano.
- **Double stops only for a real second voice**: where a harmony vocal sings together with the lead (thirds,
  sixths) the violin may take it as a double stop below the tune, if it is easy (each note on its own string,
  adjacent strings, one hand position); otherwise the harmony vocal goes to the piano as an inner voice. No double
  stops, chords or octaves for loudness alone.
- **No violin showpiece writing**: no runs, tremolo, pizzicato, harmonics, spiccato or high-position brilliance
  unless the record has a matching gesture there (a string section's tremolo, a pizzicato line, a lead's fast run),
  and then as that gesture. Dynamics follow the singer's.
- **The record's instrumental solo becomes the violin's cadenza — played the way that instrument plays it.** A
  guitar (or synth, or any lead) solo is the record's own showpiece and the one place where the violin may shine,
  but it must still sound like THAT solo: imitate the instrument's playing, do not replace it with violin
  figuration (arpeggios and scales up and down the strings sound like a violin étude, not like the guitar). For an
  electric guitar: a bend is a quick slide up into the note (`g'16\glissando gis'16`), a pre-bend release a slide
  down; octave and power-chord riffs are octave double stops and fifths, sliding between positions as the guitar
  slides (`<b b'>16\glissando <cis' cis''>8.`); chord chops are short double or triple stops in the guitar's rhythm,
  with accents; strummed chords become the top two notes of the chord, struck in the strumming rhythm; held notes
  are accented and sustained. Keep the solo in the guitar's register (usually the violin's G and D strings: warm and
  gritty), and keep its riffs and rhythm where the record plays them. Read the solo's bends and slides from the
  guitar stem (sep/sw/guitar_*.wav, pitch over time), not only from score.txt, whose notes are quantised. The
  violin's own additions are short licks in the guitar's language — blues or pentatonic runs with the blue third
  and seventh — only where the solo leaves room (the end of a phrase, the lead-in to the next sung phrase). All in
  time, inside the bars, one to one with the song. The piano keeps the band's rhythm and chords under it, below the
  violin and without its notes (no unison with the violin's double stops).

## The piano accompanies a singer

- It plays what the band plays in each bar (piano_guide.md), but leaves the tune to the violin: the right hand takes
  the band's middle texture (the guitar's or keys' figure, a harmony vocal as an inner voice), the left hand the
  bass where the song has one. Do not fill the freed right hand with extra notes: the solo-piano density is the upper
  limit, and the band's own density is the measure.
- **Room for the violin.** While the violin sings, the right hand stays below it (at least a third, better a fifth or
  more) or, for a light figure that the band really has up there, above it; never a second away from it and never
  doubling the tune in unison. On the G and D strings the violin is easily covered: the piano is lighter there.
- Where the violin rests, the piano carries the record alone — the tune or lead line included — as in the solo
  piano arrangement.
- **Dynamics are relative**: as loud as the band against the singer on the record — under the violin's p the piano is
  pp to p.

## Writing it (LilyPond)

A section file `work/<name>/duo/sections/<first>-<last>.ly` (bars zero-padded to 3 digits, e.g. `046-053.ly`), three
blocks in this order:

```
%% bars 46-53
%% VN
{
  % 46
  dis''8\mp e'' fis''4. b'8 |
  % 47
  ... |
}
%% RH
{
  % 46
  r8\p <fis' b'>8 ... |
  ...
}
%% LH
{
  % 46
  \clef bass b,8\sustainOn <fis b dis'>8 ... |
  ...
}
```

- The conventions of piano_guide.md hold for all three blocks: absolute pitches, every bar complete with a bar
  check `|` and a comment with its number, dynamics AFTER the note they belong to (`c''4\p`, not `\p c''4`), a
  dynamic at the start of each block of each section (it sets the MIDI velocity), no fermatas or tempo changes.
- The violin block in treble clef (no `\clef`); a whole bar's rest is `R2.` / `R1` etc. (the metre's length).
  `\tempo` text and character words go in the violin block (it is the top staff).
- Violin notation: slurs `( )` (only as above), `<b' gis''>4` for a double stop, `\grace`, `\glissando`, `\<` `\>`, breath `\breathe`.
  The audio preview plays every violin note bowed.
- Check your file and fix until clean:
  `.venv-mir/bin/python tools/duo_check.py work/<name> work/<name>/duo/sections/<file>.ly`
  It reports, bar by bar, everything piano_check.py does (the violin counted as one more voice: "melody … missing"
  means neither instrument plays it; "orchestration" and "showpiece" items count both instruments), plus what the
  violin cannot play, slurs that break the bowing rule, where it plays the tune in another octave than usual, where it plays without the voice or
  double-stops without a harmony vocal, and the piano doubling it in unison. The summary line says how many
  syllables the violin and the piano each carry. Every missing melody note, every compile warning, every hands and
  violin problem must be fixed; every other item fixed or a deliberate choice you can justify from the record.
