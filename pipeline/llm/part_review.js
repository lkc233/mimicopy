export const meta = {
  name: 'part-review',
  description: 'Review one finished instrument part: agents read it for musical inconsistencies, check each against the stem, and write corrections',
  whenToUse: 'After pipeline/score.py, for a part that looks or sounds wrong. args: {root, name, part, bars: [[a, b], ...]} (bar ranges of about 24 bars, cut at section starts); then tools/part_review.py --apply and pipeline/score.py',
  phases: [{ title: 'Review', detail: 'one agent per bar range' }],
}
// Song-independent: everything song-specific comes from work/<name>/.
const ROOT = args.root
const NAME = args.name
const PART = args.part
const W = `${ROOT}/work/${NAME}`
const PY = `cd ${ROOT} && .venv-mir/bin/python tools/part_review.py work/${NAME} ${PART}`
const pad = n => String(n).padStart(3, '0')
const RES = {
  type: 'object',
  properties: {
    edits: { type: 'integer', description: 'number of edits written (0 when no fix file or only open questions)' },
    what: { type: 'string', description: 'two or three sentences: what you changed and on what evidence, and what stays open' },
  },
  required: ['edits', 'what'],
}

phase('Review')
const results = await parallel(args.bars.map(([a, b]) => () => agent(
`You review bars ${a}-${b} of the part "${PART}" of the transcription in ${W}.

Read first: ${ROOT}/pipeline/llm/part_review_guide.md (how to suspect and what counts as evidence; follow it), the
header of ${W}/score/score.txt (first 15 lines: metre, key, inventory) and ${W}/ear_checks.md if it exists (ground
truth from a listener).

Then:
1. The whole song's sheet, for the sections and the repeats: \`${PY} 2>/dev/null\`. Your bars are ${a}-${b}; the
   rest is context.
2. List the suspects in your bars (guide, step 1). Keep the list short: what a musician would stop at.
3. Measure each one: \`${PY} --probe BAR PITCH [PITCH...] 2>/dev/null\` (guide, step 2).
4. If something changes or stays open, write ${W}/part_fix/${PART}/${pad(a)}-${pad(b)}.json as the guide describes
   (create the directory). Edit only bars ${a}-${b}. If nothing is wrong, write no file.

Return your summary.`,
  { label: `review ${a}-${b}`, phase: 'Review', schema: RES })))
return args.bars.map(([a, b], i) => ({ bars: [a, b], ...(results[i] || { edits: 0, what: 'agent failed' }) }))
