export const meta = {
  name: 'inst-transcribe',
  description: 'A language model decides the notes of the instrument parts (bass, guitar...) from all note-model runs and the stems, with the whole song in view: form, passages, consistency across repeats',
  whenToUse: 'After pipeline/run.py and a first pipeline/score.py. args: {root, name, parts: ["bass", "guitar", ...]}',
  phases: [
    { title: 'Form', detail: 'one agent maps the form: which passages repeat which, bar for bar' },
    { title: 'Transcribe', detail: 'one agent per part and passage writes its notes from the evidence sheet and checks them' },
    { title: 'Repeats', detail: 'one agent per part and group of repeated passages makes the statements consistent' },
    { title: 'Check', detail: 'one agent per part checks the whole part' },
  ],
}

// Run from Claude Code: Workflow({scriptPath: "<root>/pipeline/llm/inst_transcribe.js",
//   args: {root: "<repo>", name: "<song>", parts: ["bass", "guitar"]}})
// then: pipeline/score.py work/<song>  (reads notes/<part>_llm/*.json)
// Song-independent: everything song-specific comes from work/<name>/.
const ROOT = args.root
const NAME = args.name
const W = `${ROOT}/work/${NAME}`
const PY = `cd ${ROOT} && .venv-mir/bin/python`
const pad = n => String(n).padStart(3, '0')
const dir = part => `${W}/notes/${part}_llm`
const file = (part, a, b) => `${dir(part)}/${pad(a)}-${pad(b)}.json`
const SHEET = part => `${PY} tools/inst_sheet.py work/${NAME} ${part}`
const CHECK = (part, f) => `${PY} tools/inst_check.py work/${NAME} ${part} ${f}`
const READ = `First read ${ROOT}/pipeline/llm/inst_guide.md (what goes wrong between separation and notes, and how to decide), ` +
  `and ${W}/ear_checks.md if it exists (cases a listener confirmed for this song: ground truth). ` +
  `${W}/score/score.txt has the whole song bar by bar (chords, the decided vocal line and lyrics, the current machine notes of every part).`

phase('Form')
const FORM = {
  type: 'object',
  properties: {
    form: { type: 'string', description: 'the form in words (intro, verse 1, ..., with bars)' },
    passages: {
      type: 'array', description: 'consecutive passages covering EVERY bar of the song from 1 to the last, in order',
      items: { type: 'object', properties: {
        first: { type: 'integer' }, last: { type: 'integer' },
        group: { type: 'string', description: 'passages that are statements of the same music share a group name (e.g. "chorus-a"); a passage that occurs once has its own' },
        label: { type: 'string' },
      }, required: ['first', 'last', 'group', 'label'] },
    },
  },
  required: ['form', 'passages'],
}
const form = await agent(`${READ}
Map the form of the whole song for the instrument transcribers. Print the bar-by-bar similarity table:
  ${PY} tools/inst_sheet.py work/${NAME} --form
and read score.txt (chords, vocal, lyrics). Cut the song into consecutive passages (each 4-12 bars, covering every bar,
boundaries where the music's sections begin). Give passages that are statements of the same music (same chords and
band parts bar for bar, e.g. every chorus; the lyrics may differ) the same group name, and make statements of a group the
same length and aligned bar for bar where the music allows (an extra or missing bar at the end is fine: say so in label).
Do not write any files.`, { label: 'form', phase: 'Form', schema: FORM })
log(form.form)
const passages = form.passages.flatMap(p => {   // long passages are cut so that one agent reads at most 10 bars
  const n = Math.ceil((p.last - p.first + 1) / 10)
  return Array.from({ length: n }, (_, i) => ({ ...p,
    first: p.first + Math.floor(i * (p.last - p.first + 1) / n),
    last: p.first + Math.floor((i + 1) * (p.last - p.first + 1) / n) - 1, piece: i }))
})
const groups = {}
for (const p of form.passages) (groups[p.group] = groups[p.group] || []).push(p)
const where = p => {
  const others = groups[p.group].filter(q => q.first !== p.first)
  return others.length ? `The same music also comes at ${others.map(q => `bars ${q.first}-${q.last}`).join(', ')} (${p.group}): print those bars too and compare.` : ''
}

await agent(`For each of these directories that exists, rename it by appending _prev (remove an older _prev first): ${args.parts.map(dir).join(' ')}. Then create them empty. Do nothing else.`,
  { label: 'prepare', phase: 'Transcribe', effort: 'low' })

phase('Transcribe')
const DONE = {
  type: 'object',
  properties: { check: { type: 'string', description: 'the SUMMARY line of the last check' }, remarks: { type: 'string' } },
  required: ['check', 'remarks'],
}
const jobs = args.parts.flatMap(part => passages.map(p => ({ part, ...p })))
const written = (await parallel(jobs.map(j => () => agent(`${READ}
You transcribe the ${j.part.toUpperCase()} part. YOUR PASSAGE: bars ${j.first}-${j.last} (${j.label}).
FORM of the song: ${form.form}
${where(j)}
1. Print the evidence: ${SHEET(j.part)} ${Math.max(1, j.first - 1)} ${j.last + 1}
   (and the same for the other statements of this music). Read every line; look at the vocal and chord columns.
2. Decide what the ${j.part} plays, following the guide, and write ${file(j.part, j.first, j.last)} (only notes that START in bars ${j.first}-${j.last}).
3. Run ${CHECK(j.part, file(j.part, j.first, j.last))} and fix until every remaining report is a deliberate decision (say which in remarks).
Write only your own file.`, { label: `${j.part} ${j.first}-${j.last}`, phase: 'Transcribe', schema: DONE })
  .then(r => r && ({ ...j, ...r }))))).filter(Boolean)
if (written.length < jobs.length) log(`WARNING: ${jobs.length - written.length} passage(s) not written`)

phase('Repeats')
const multi = Object.entries(groups).filter(([, ps]) => ps.length > 1)
const EDIT = {
  type: 'object',
  properties: { changes: { type: 'array', items: { type: 'string' }, description: 'bar:slot, before -> after, reason' },
    check: { type: 'string' } },
  required: ['changes', 'check'],
}
const edited = (await parallel(args.parts.flatMap(part => multi.map(([g, ps]) => () => {
  const files = passages.filter(p => p.group === g).map(p => file(part, p.first, p.last))
  const notes = written.filter(w => w.part === part && w.group === g).map(w => `${w.first}-${w.last}: ${w.remarks}`)
  return agent(`${READ}
YOU ARE THE EDITOR of the ${part.toUpperCase()} in the passages "${g}": ${ps.map(p => `bars ${p.first}-${p.last} (${p.label})`).join(', ')} —
statements of the same music. Their files (written by different transcribers): ${files.join(' ')}
Transcribers' remarks: ${JSON.stringify(notes)}
Compare the statements bar for bar (bar i of one with bar i of the others). Where they differ, print the evidence for
all of them (${SHEET(part)} <first> <last>) and decide: a real variation of the band (each place's own evidence supports
its own reading: keep it), or a misjudgment (a dropout, a leak kept in one place, an octave error, a different reading of
the same sound: fix it, in the place that is wrong). Also make the pattern of one bar consistent where the evidence allows.
Edit only these files, keep their format, and rerun ${CHECK(part, '<file>')} on each file you changed.`,
    { label: `${part} ${g}`, phase: 'Repeats', schema: EDIT }).then(r => r && ({ part, group: g, ...r }))
})))).filter(Boolean)

phase('Check')
const final = (await parallel(args.parts.map(part => () => agent(`${READ}
The ${part} part is written in ${dir(part)}/ (one file per passage). Run
  ${CHECK(part, '--all')} --quiet
Fix format errors and seam problems (a note duplicated or lost at a passage boundary: each file holds only notes that start in its bars).
Do not re-decide the music. Return the SUMMARY line.`, { label: `check ${part}`, phase: 'Check', effort: 'low' })))).filter(Boolean)

return { form: form.form, passages: passages.length, written: written.length,
  edits: edited.map(e => `${e.part} ${e.group}: ${e.changes.length} changes`), final }
