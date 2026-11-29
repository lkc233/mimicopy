export const meta = {
  name: 'vocal-transcribe',
  description: 'A language model decides the notes of a sung part (lead or backing) from the evidence sheet: passages, whole-song edit, close review',
  whenToUse: 'After pipeline/run.py (and for backing: GAME + RMVPE on sep/backing.wav). args: {root, name, part: "lead"|"backing", chunks}',
  phases: [
    { title: 'Transcribe', detail: 'one agent per passage writes its notes from the evidence sheet' },
    { title: 'Edit', detail: 'one agent maps the repeats of the whole song and makes the readings consistent' },
    { title: 'Review', detail: 'one agent per passage re-reads fast spots, turns and unpitched morae at 20 ms' },
    { title: 'Write', detail: 'one agent writes the final notes file' },
  ],
}

// Run from Claude Code with the Workflow tool: {scriptPath: "<root>/pipeline/llm/vocal_transcribe.js",
//   args: {root: "<repo>", name: "<song>", part: "lead", chunks: <output of evidence_sheet.py --chunks>}}
// Song-independent: everything song-specific comes from work/<name>/ (evidence, ear_checks.md).
const ROOT = args.root
const NAME = args.name
const BK = args.part === 'backing'
const OUTFILE = `${ROOT}/work/${NAME}/notes/${BK ? 'backing' : 'vocal'}_llm.json`
const SHEET = `cd ${ROOT} && .venv-mir/bin/python tools/evidence_sheet.py work/${NAME}${BK ? ' --backing' : ''}`
const READ = `First read ${ROOT}/pipeline/llm/vocal_guide.md${BK ? ` and ${ROOT}/pipeline/llm/backing_guide.md` : ''} (how to decide notes), ` +
  `and ${ROOT}/work/${NAME}/ear_checks.md if it exists (cases a listener confirmed for this song: ground truth). ` +
  `Print the evidence sheet with: ${SHEET} <first bar> <last bar>   and the 20 ms view with: ${SHEET} --fine <first bar> <last bar>. ` +
  `${BK ? 'You are transcribing the BACKING vocals.' : 'You are transcribing the LEAD vocal melody.'} Do not write any files unless told to.`

const ROW = {
  bar: { type: 'integer' }, slot: { type: 'integer' }, length: { type: 'integer' },
  pitch: { type: 'string', description: 'sharps only, e.g. C#4' },
  lyric: { type: 'string' }, certain: { type: 'boolean' },
  ...(BK ? { role: { type: 'string', enum: ['harmony', 'unison', 'solo'] } } : {}),
  why: { type: 'string', description: 'one short sentence when you departed from the note model or are unsure; else empty' },
}
const NOTES = {
  type: 'object',
  properties: {
    notes: { type: 'array', items: { type: 'object', properties: ROW, required: Object.keys(ROW) } },
    remarks: { type: 'string', description: 'doubtful spots, suspected misalignment, what this passage does' },
  },
  required: ['notes', 'remarks'],
}

phase('Transcribe')
const drafts = (await parallel(args.chunks.map(([a, b]) => () => agent(`${READ}
YOUR PASSAGE: bars ${a}–${b}. Print the sheet for bars ${Math.max(1, a - 1)}–${b + 1} and write ONLY the notes that START in bars ${a}–${b}. Read every line. Use the 20 ms view where notes are fast or the evidence unclear. You may print other bars to compare with a repeat of the same phrase. Notes in time order, no overlaps.`,
  { label: `bars ${a}-${b}`, phase: 'Transcribe', schema: NOTES }).then(r => r && ({ bars: [a, b], ...r }))))).filter(Boolean)
if (drafts.length < args.chunks.length) log(`WARNING: ${args.chunks.length - drafts.length} passage(s) returned nothing`)

phase('Edit')
const EDIT = {
  type: 'object',
  properties: {
    repeats: { type: 'string', description: 'the form of the song: which bar ranges repeat which (e.g. "chorus 46-62 = 116-132"), for the reviewers' },
    notes: NOTES.properties.notes,
    changes: { type: 'array', items: { type: 'string' }, description: 'bar:slot, before -> after, reason' },
  },
  required: ['repeats', 'notes', 'changes'],
}
const edited = await agent(`${READ}
YOU ARE THE EDITOR of the whole song. Passage transcribers (each saw ~8 bars) wrote the notes below.
1. Map the form: find the repeats (section labels in the sheet are a hint; trust the notes and lyrics rhythm).
2. Where repeats disagree, print the sheet for both places and decide: real variation (each place's evidence supports its own reading) or misjudgment? Fix only misjudgments.
3. Check the seams between passages: duplicated, dropped or cut notes.
4. Re-examine notes marked not certain and the remarks.
5. Sanity pass: implausible leaps, isolated out-of-key notes, chains of chromatic 16ths (slide debris).
Return ALL notes of the song in time order (no overlaps), the form map, and your changes.

PASSAGES:
${JSON.stringify(drafts)}`, { label: 'editor', phase: 'Edit', schema: EDIT })

phase('Review')
const REVIEW = {
  type: 'object',
  properties: { notes: NOTES.properties.notes, changes: { type: 'array', items: { type: 'string' } } },
  required: ['notes', 'changes'],
}
const all = edited.notes
const reviewed = (await parallel(args.chunks.map(([a, b]) => () => agent(`${READ}
YOU ARE A REVIEWER of bars ${a}–${b}. The current notes of the song and its form map are below.
Check, with the 20 ms view, every spot of these kinds in your bars:
- adjacent short notes (1–2 slots), especially two adjacent notes on the SAME pitch: two morae a step apart flattened into one repeated pitch? (guide rule 5) — or a turn, slide, scoop or overshoot inside ONE mora written as extra notes (it must be one note, rules 4–5), or two legato morae / ん / っ / a long vowel split into two notes on one pitch? (rules 2–3)
- every note whose f0 is mostly absent (whispered or devoiced mora): is it a note, and what pitch do the voiced repeats give? (rule 1)
Before deciding, look at the same spot in the repeats (form map). Change only what the evidence supports.
Return ALL notes that start in bars ${a}–${b} (changed or not, time order, no overlaps) and your changes.

FORM: ${edited.repeats}
NOTES: ${JSON.stringify(all.filter(n => n.bar >= a - 1 && n.bar <= b + 1))}`,
  { label: `review ${a}-${b}`, phase: 'Review', schema: REVIEW }).then(r => r && ({ bars: [a, b], ...r }))))).filter(Boolean)

// passages the review lost keep the editor's notes
const final = []
for (const [a, b] of args.chunks) {
  const r = reviewed.find(x => x.bars[0] === a)
  final.push(...(r ? r.notes : all).filter(n => n.bar >= a && n.bar <= b))
}
for (const n of all) if (!args.chunks.some(([a, b]) => n.bar >= a && n.bar <= b)) final.push(n)
final.sort((x, y) => x.bar - y.bar || x.slot - y.slot)

phase('Write')
const rows = final.map(n => [n.bar, n.slot, n.length, n.pitch, n.lyric, n.certain, ...(BK ? [n.role] : [])])
const body = JSON.stringify({
  notes: rows,
  doubtful: final.filter(n => !n.certain).map(n => `${n.bar}:${n.slot} ${n.pitch} ${n.why || ''}`),
  changes: edited.changes, changes_review: reviewed.flatMap(r => r.changes), form: edited.repeats,
})
await agent(`If ${OUTFILE} exists, copy it to ${OUTFILE.replace('.json', '_prev.json')} first. Then write the following JSON, exactly as given, to ${OUTFILE}. Do nothing else.
${body}`, { label: 'write', phase: 'Write' })
return { file: OUTFILE, notes: rows.length, changes: edited.changes.length, review_changes: reviewed.flatMap(r => r.changes).length, form: edited.repeats }
