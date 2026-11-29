export const meta = {
  name: 'vocal-fix',
  description: 'Targeted repair of the decided lead vocal: one agent per suspect passage looks at a pitch/onset plot and the evidence, and rewrites only those bars',
  whenToUse: 'After vocal_transcribe.js (lead). args: {root, name, ranges: [[a, b], ...]} from tools/vocal_fix.py --suspects; then tools/vocal_fix.py --apply and pipeline/score.py',
  phases: [{ title: 'Fix', detail: 'one agent per suspect passage' }],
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

phase('Fix')
const results = await parallel(args.ranges.map(([a, b]) => () => agent(
`You repair the decided lead vocal of bars ${a}-${b} of ${W} (a Japanese song). Programs flagged this passage: the
written notes may not match what was sung (pitch, onset/rhythm, or sung notes written as rests).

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
return args.ranges.map(([a, b], i) => ({ bars: [a, b], ...(results[i] || { changed: false, what: 'agent failed' }) }))
