# Backing vocals: what is different from the lead

Everything in `vocal_guide.md` applies. In addition:

- Use the sheet in backing mode: `tools/evidence_sheet.py work/<name> --backing <first> <last>` (and `--fine`).
  Level and f0 are then those of `sep/backing.wav`; `ld` marks slots where the lead is louder; a `lead` column shows
  the lead note already decided (`notes/vocal_llm.json`), so the harmony interval can be read against it.
- `sep/backing.wav` is whatever the lead/backing separation did not call the lead. It contains:
  (a) harmony lines — typically a 3rd or 6th above or below the lead, in its rhythm and words, or sustained
  pads on chord tones; (b) unison or octave doubles of the lead; (c) backing vocals alone while the lead rests;
  (d) leftovers that are not backing vocals: the lead's own bleed (same pitch and onsets as the lead, much
  quieter), the lead's reverb tail, and sometimes instrument bleed (steady pitch, no syllable-like attacks).
  Write notes only for (a)–(c).
- The pitch tracker follows one voice (the loudest). Write that one line.
- A loud, word-like backing line where the lead sheet is empty may be the lead singer put on the wrong track by
  the separation: write it as solo and say so in your remarks.
- Each note gets a role: `harmony` (a different pitch from the lead while the lead sings), `unison` (the lead's
  pitch or its exact octave, with the lead: the score leaves these out), `solo` (the lead is silent).
- Output rows are `[bar, slot, length, "pitch", "lyric", certain, "role"]`.

## The backing singers' own words

Japanese lyric sheets put the backing singers' own lines in brackets （…）. They are aligned on the backing stem
(`notes/backing_lyrics_align.json`) and appear in the sheet's lyric column as `b:せ`. Where the backing vocals sing
alone or answer the lead, take the lyrics from these morae (rules 1–3 and 5 of vocal_guide.md apply: one note per
mora, a mora that the note model did not separate is merged into the note it is sung on, e.g. "しい"). Where they sing
the lead's words in harmony, take the lead's morae. Every sung backing note has a lyric.
