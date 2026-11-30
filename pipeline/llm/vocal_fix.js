export const meta = {
  name: 'vocal-fix',
  description: 'Targeted repair of the decided lead vocal: suspect passages (flagged by programs, or found by reading the line as music) are checked on a pitch/onset plot and only those bars are rewritten',
  whenToUse: 'After vocal_transcribe.js (lead). args: {root, name, ranges: [[a, b], ...]} from tools/vocal_fix.py --suspects; or {root, name} alone: an agent first reads the whole line for musical inconsistencies and its findings are the ranges. Then tools/vocal_fix.py --apply and pipeline/score.py',
  phases: [{ title: 'Read', detail: 'one agent reads the whole line as music (only without ranges)' }, { title: 'Fix', detail: 'one agent per suspect passage' }],
}
// Song-independent: everything song-specific comes from work/<name>/.
const ROOT = args.root
const NAME = args.name
const W = `${ROOT}/work/${NAME}`
const PY = `cd ${ROOT} && .venv-mir/bin/python`
const pad = n => String(n).padStart(3, '0')
const RES = {
  type: 'object',
  properties: {
    changed: { type: 'boolean', description: 'true when you wrote a fix file' },
    what: { type: 'string', description: 'one or two sentences: what was wrong and what you changed (or why it was right)' },
  },
  required: ['changed', 'what'],
}

const FOUND = {
  type: 'object',
  properties: {
    suspects: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          bars: { type: 'array', items: { type: 'integer' }, description: '[first bar, last bar], at most 4 bars' },
          why: { type: 'string', description: 'what is suspect and what it is compared with (name the twin bars of a repeat)' },
        },
        required: ['bars', 'why'],
      },
    },
  },
  required: ['suspects'],
}

let ranges = args.ranges
if (!ranges) {
  phase('Read')
  const found = await agent(
`You read the decided lead vocal of ${W} (a Japanese song) as a musician reads a lead sheet, looking for what is
probably a transcription mistake. You cannot hear it; whatever you find will be checked on the audio by someone else,
so list what is worth a look and nothing more.

The line: \`${PY} tools/vocal_fix.py work/${NAME} --sheet\` (sections, chords, notes with their mora). Also read
${W}/ear_checks.md if it exists (ground truth from a listener).

Suspect:
- Repeats. Verses, pre-choruses and choruses return with the same melody. Line the statements up bar by bar: a phrase
  that differs from its twin(s) in a pitch, in where a note starts, or in a note that is missing or extra, is suspect
  in the version that is the odd one out. Different lyrics bring small differences in rhythm (a mora more or less);
  those are normal. A different pitch on the same melodic step is not.
- Harmony. A long or accented note that is neither a chord tone nor a plausible tension of the bar's chord and does
  not resolve by step.
- Line. A leap of a seventh or more to a short note and back (an octave or harmonic error), a single note a semitone
  off the key between diatonic neighbours.
- Rhythm. A phrase start or a long note one slot off the beat where the same phrase elsewhere sits on it.

Not suspect: ornaments, pickups, a held note that is shorter in one statement, the last chorus ending differently.
Bars marked "fixed" were already rewritten from a plot of the audio: trust them, and use them as the reference when
their twin differs.

Return at most 12 passages, the most telling first, each at most 4 bars, with the reason and the twin bars to compare.
An empty list is a fine answer.`,
    { label: 'read the line', phase: 'Read', schema: FOUND })
  ranges = (found ? found.suspects : []).filter(x => x.bars && x.bars.length === 2).map(x => [x.bars[0], x.bars[1], x.why])
  log(`${ranges.length} passages to check`)
}

phase('Fix')
const results = await parallel(ranges.map(([a, b, why]) => () => agent(
`You repair the decided lead vocal of bars ${a}-${b} of ${W} (a Japanese song). ${why
  ? `A musician reading the line flagged this passage: ${why}\nThat is a suspicion from the notes alone. The audio decides: if the plot shows the written notes are what was sung, change nothing. If a twin passage is named, plot it too and compare the two curves.`
  : `Programs flagged this passage: the
written notes may not match what was sung (pitch, onset/rhythm, or sung notes written as rests).`}

Read first: ${ROOT}/pipeline/llm/vocal_guide.md (the judging principles) and ${W}/ear_checks.md if it exists (ground
truth from a listener).

Then look:
1. Draw the passage: \`${PY} tools/vocal_fix.py work/${NAME} --plot ${a} ${b}\` and LOOK at the PNG it prints with the
   Read tool. Grey curve = the sung pitch; orange bars = the written notes with their mora; blue ticks = each mora's
   aligned start; shaded band = loudness. Bar lines (black), beat lines (grey) and slot lines (light) are drawn; the
   number of slots per bar is in the evidence sheet header.
2. The current notes: \`${PY} tools/vocal_fix.py work/${NAME} --notes ${a} ${b}\` - rows [bar, slot, length, "C#4",
   "mora", certain], slots 0-based within the bar.
3. The evidence sheet: \`${PY} tools/evidence_sheet.py work/${NAME} ${a} ${b}\` (and --fine for a fast spot).

Decide by the guide: write the pitch where the voice settles (not scoops, vibrato or a falling tail), each mora where
it is sung (its onset, not where a note model put it), and do not leave sung morae as rests. Keep notes that are right.

If something must change, write ${W}/vocal_fix/${pad(a)}-${pad(b)}.json as
{"bars": [${a}, ${b}], "notes": [[bar, slot, length, "C#4", "mora", true], ...]} holding ALL the notes of bars ${a}-${b}
after your fix (it replaces them). Notes must not overlap and must stay inside bars ${a}-${b}. If nothing is wrong,
write no file. Then return your summary.`,
  { label: `fix ${a}-${b}`, phase: 'Fix', schema: RES })))
return ranges.map(([a, b, why], i) => ({ bars: [a, b], ...(why ? { flagged: why } : {}), ...(results[i] || { changed: false, what: 'agent failed' }) }))
