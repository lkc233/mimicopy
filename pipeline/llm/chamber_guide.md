# Arranging a song for strings and piano (piano trio, quartet, quintet), in the song's own style

This file is song-independent. Read `pipeline/llm/piano_guide.md` and `pipeline/llm/duo_guide.md` too: what they say
about the model (the record), the record's own arc, the tune's skeleton, bowing a sung line, the piano's hands and
the LilyPond conventions holds here. This file says what changes when the ensemble is a group of solo strings with
piano, written for professional players.

The song comes from the transcription (`work/<name>/score/`): `score/score.txt` is the source text. Bars of the
arrangement correspond ONE TO ONE to the bars of the song (same numbers, same metre, same length).

## The model: the record, played by a chamber ensemble

A listener should hear the record; the players should find a real piece of chamber music on their stands. Both at
once is the craft asked for here. It does not come from adding things — no new counter-melodies, no reharmonisation,
no runs, no imitation or fugato, no showpiece writing the record does not have. It comes from the things a good
arranger does with given material:

- **casting**: who sings, in which register, and how that changes over the form;
- **voice leading**: every instrument has a line that connects, not a row of chord tones;
- **spacing and balance**: the tune is always heard, the bass is clear, nothing is thick in the middle;
- **idiom**: each part lies well on its instrument and is marked as a player needs it (bowing, articulation,
  dynamics, clefs, rests);
- **seams**: sections join, entries are prepared, nobody starts or stops without a reason the record gives.

## Where every part of the record goes

Read in `score.txt` what the record plays in each bar. Every instrument of the ensemble takes something the record
has there; an instrument with nothing to take rests.

- **The voice goes to one string instrument at a time** — the singer of that passage (below).
- **The record's strings go to the other strings, at pitch.** Their top line and their lowest line are kept
  exactly (the top line by the highest free instrument, the lowest by the cello); the inner voices are shared out by
  register. A string part on the record with four voices fits the strings one to one where nobody sings (intro,
  interludes, outro): reproduce it. Where one instrument sings, one voice of the record's strings has to go: drop a
  doubling, or the inner voice the piano's chord already holds — never the top line, never the bass. A double stop
  may keep a dropped voice where it is easy (below).
- **The record's piano goes to the piano, as it is played**: its figure, its register, its bass. Clean it rather
  than copy it: the transcription's stray notes, one-slot offsets and doubled strikes are not part of the figure.
  The piano does not take the tune while a string instrument sings it (unless the record's piano doubles the voice
  there), and it is not thickened to make up for anything. Where the record's piano has the lead (an intro hook, an
  interlude), the piano keeps it.
- **Other pitched parts** (guitar, synth, bass guitar): the bass line to the cello and the piano's left hand; a lead
  line to a free string instrument; a figure to the piano or, if it is a sustained or bowed-sounding line, to an
  inner string. A pad the strings or the pedal already cover is left out.
- **Drums are not scored.** Their drive is felt where the record's pitched parts already move with them: accents,
  shorter bows, the weight of the left hand. No percussive effects, no invented rhythm figures.
- **Where the record has no strings, the accompanying strings rest.** A verse with voice and piano alone is one
  string instrument singing with the piano. This contrast is the record's own, and the entry of the full strings
  where the record brings them in is the strongest effect the arrangement has. Do not fill the rests.

## Casting the tune

- **One singer per passage, chosen for the whole form.** Decide for every passage which string instrument sings
  and in which octave, so that the colours follow the record's arc: its most intimate passage and its fullest one
  should not sound alike. Typical: the first violin at sung pitch as the main voice; the viola or the cello (in its
  tenor register, an octave below the voice or at pitch) for a quieter verse or a bridge; the first violin, possibly
  an octave above the voice, for the last and fullest chorus; a second instrument doubling at the octave or in
  unison only at the record's biggest moment. Returns of the same passage keep their casting unless the record
  makes that return different.
- **Change singer only where the singer breathes**: at a section or phrase boundary, never inside a phrase. The
  instrument that stops singing goes back into the texture (or rests) with a prepared entry, not in mid-bar.
- **The singer's octave is fixed within a passage.** No octave jump for single high or low notes.
- **Everything the duo guide says about the violin as singer holds for whoever sings**: the tune's skeleton, one
  syllable per bow (a slur only over one syllable's notes), breaths where the singer breathes, long notes shaped.
- **The last note of a phrase is held longer than it was sung.** A singer's last syllable dies away in the breath
  and in the room; a bowed note written with the sung length stops dead and the phrase sounds cut off. Hold the
  phrase's last note to the next beat at least, and a beat longer where the rest that follows allows, leaving the
  breath (a quaver's rest or more) before the next phrase. A last note of a quaver or less becomes a crotchet. Let
  it fall away (`\>`) rather than stop.
- **A harmony vocal** of the record goes to another string instrument a third or sixth away, in the singer's
  rhythm, bowed like the singer.
- **Room for the singer.** When a lower instrument sings, the instruments above it play softly and thinly (a held
  note, not a moving line) or rest, and the piano's right hand stays out of its octave. Nobody plays a second away
  from the tune; nobody doubles it in unison by accident.

## The accompanying strings: lines, not chord tones

- **Each instrument keeps its voice.** Follow each voice of the record's string chords from chord to chord and give
  it to one instrument for the whole phrase: common tones are held or re-bowed, the others move by step where the
  record's voicing allows. If the transcription spells the same chord differently from bar to bar (a note missing
  here, an octave added there), compare the repeats and neighbouring bars and write the voicing the passage clearly
  has; do not jump after every transcribed note.
- **No crossing** between neighbouring instruments unless one of them sings or the record's lines cross.
- **Spacing**: wide at the bottom, close at the top. Nothing between the cello's bass note and the next voice within
  a third below C3. The second violin and viola do not both sit in the singer's octave.
- **Rhythm as the record's strings have it**: held chords stay held (a long bow, re-taken where the harmony
  changes), moving lines move, short chords are short. Do not animate a held chord with invented repeated notes or
  arpeggios to keep the players busy; a pad is a legitimate part.
- **Double stops** are for a voice of the record that would otherwise be lost, in a slow or held texture, and easy:
  sixths, thirds, an open string with a stopped note, an octave. No fifths across two strings in tune-critical
  places, no double stops in running notes, not more than two notes except a single rolled final chord.
- **Registers**: violins from G3, comfortably up to about A6 for a climax; the viola from C3, its strength between
  C3 and A5 (treble clef above about C5 for longer passages); the cello from C2, singing in the tenor register up to
  about A4–C5 (tenor clef there for longer passages). Return to the instrument's normal clef before the end of
  every section file.

## Marking the parts as a player needs them

- **Bowing of accompanying lines**: slurs show the bow. A legato line is slurred by beat or half bar (longer in
  piano, shorter in forte: one bow lasts about 4 seconds at p, 2 at f); a held chord longer than that is tied and
  re-bowed at a bar line or with the harmony; separate notes carry no slur. Never slur across a rest or over a
  repeated pitch.
- **Articulation where the record has it**: tenuto for sustained separate notes, staccato or accents for short and
  marked ones, `pizz.` / `arco` only where the record's strings are plucked (and an `arco` in time: a bar's rest or a
  long note before it), tremolo only where the record has one.
- **Dynamics in every part**: a mark at every entry after a rest and at the start of every block; the singer one
  level above the accompaniment; hairpins where the record swells or falls away. The level follows the record's
  loudness; a soft song lives between pp and mf, and ff is for its biggest moment only.
- **Rests**: a whole bar's rest is `R1` (the metre's length), so that the parts show multi-bar rests.
- Tempo and character words go in the first block (the top staff) only.

## The piano in the ensemble

- The pianism rules of `piano_guide.md` hold (five notes and a tenth per hand, pedal with the harmony, no mud below
  C3). The measure of density is the record's piano in that bar, not a solo arrangement.
- With the cello on the bass line, the left hand keeps the record's own left hand; it does not add octaves for
  weight. Where the record's strings and piano share the bass note, both play it, as on the record.
- Where every string instrument rests except the singer, the piano is the record's accompaniment alone and keeps
  its own lightness.

## The transcription is not the truth

`score.txt` comes from an automatic transcription that a listener has checked only in part. Use musical sense
where it is plainly rough: a string chord entering one slot before the beat is on the beat; a single note that is
absent from one statement of a passage but present in its repeats is there; a note that fits no chord and appears
once is probably not. Do not go further than that: the harmony, the lines and the rhythm of the record stand as
transcribed. Where you corrected something, say so in your notes.

## Writing it (LilyPond)

A section file `work/<name>/chamber/sections/<first>-<last>.ly` (bars zero-padded to 3 digits), one block per staff
in score order. For a piano quintet:

```
%% bars 46-53
%% VN1
{
  % 46
  \tempo "Più mosso" dis''8\mf e'' fis''4. b'8 r4 |
  ...
}
%% VN2
{
  % 46
  b'2\p( a'2) |
  ...
}
%% VA
{
  % 46
  fis'1\p~ |
  ...
}
%% VC
{
  % 46
  b,1\p |
  ...
}
%% RH
{ ... }
%% LH
{ ... }
```

- Tags: `VN1` `VN2` (or `VN` for a single violin), `VA`, `VC`, `RH`, `LH`; all section files of a piece have the
  same blocks. The build sets the clefs (treble, alto, bass; the left hand in bass): write a `\clef` only for a
  change, and change back.
- The conventions of `piano_guide.md` hold for every block: absolute pitches, every bar complete with a bar check
  `|` and a comment with its number, dynamics AFTER the note they belong to, no fermatas or tempo changes.
- String notation: slurs `( )`, ties `~`, `<e' cis''>2` for a double stop, `-.` `--` `->`, `^"pizz."` / `^"arco"`,
  `\<` `\>` `\!`, `\breathe`, `\grace`, `\glissando`. The audio preview plays every string note bowed and legato.
- Check your file and fix until clean:
  `.venv-mir/bin/python tools/chamber_check.py work/<name> work/<name>/chamber/sections/<file>.ly`
  It reports who carries the tune in which bars and octave, sung syllables nobody plays, how much of each part of
  the record is kept (and the bars keeping less than half), the record's top string line, notes nothing on the
  record plays, strings playing where the record has none, the bass, harmony clashes, what a string instrument
  cannot play, slurs that break the bowing rules, crossings, unison doublings of the tune, and the piano's hands.
  It decides nothing. Every compile warning, every missing melody note, every unplayable item must be fixed; every
  other item is fixed or is a choice you can justify from the record (the record's strings are never kept 100%
  while an instrument sings; a bar under half is worth a second look).
