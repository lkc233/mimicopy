export const meta = {
  name: 'duo-revise',
  description: "Revise sections of an existing violin-and-piano arrangement after a listener's feedback, then check the seams",
  whenToUse: 'After pipeline/llm/duo_arrange.js, when the listener reports a problem. args: {root, name, sections, feedback}',
  phases: [
    { title: 'Revise', detail: 'one agent per section rewrites it according to the feedback and the guides' },
    { title: 'Seams', detail: 'one agent assembles the piece and fixes the joins' },
  ],
}

// args.feedback: what the listener said (verbatim) plus what was found (e.g. "the piano covers the violin in bars 30-40"),
// args.sections: as for duo_arrange.js (only the sections to revise)
const ROOT = args.root
const NAME = args.name
const W = `${ROOT}/work/${NAME}`
const pad = n => String(n).padStart(3, '0')
const file = (a, b) => `${W}/duo/sections/${pad(a)}-${pad(b)}.ly`
const CHECK = f => `cd ${ROOT} && .venv-mir/bin/python tools/duo_check.py work/${NAME} ${f}`
const READ = `Read ${ROOT}/pipeline/llm/duo_guide.md and ${ROOT}/pipeline/llm/piano_guide.md first (re-read them even if you know them: ` +
  `they may have been updated after this feedback). The song is ${W}/score/score.txt (bar by bar: chords, each part's notes as slot:pitch/length, lyrics).`
const DONE = {
  type: 'object',
  properties: {
    check: { type: 'string', description: 'summary line of the last duo_check run' },
    changed: { type: 'string', description: 'what you changed, in two sentences' },
  },
  required: ['check', 'changed'],
}

phase('Revise')
const done = (await parallel(args.sections.map(([a, b]) => () => agent(`${READ}
A LISTENER heard the arrangement and said: ${args.feedback}

YOUR SECTION: ${file(a, b)} (bars ${a}–${b}). Read it, and bars ${Math.max(1, a - 1)}–${b + 1} of score.txt.
Rewrite it so that it answers the feedback and follows the guides, keeping what already works (the melody, who
plays it, the section's role in the arc). Keep the same file, format (VN, RH, LH) and bars. Then run:
  ${CHECK(file(a, b))}
and fix until clean (a "cannot find start of piano pedal" warning at the very first bar is only an artefact of
checking the section alone). Write only your own section file.`,
  { label: `bars ${a}-${b}`, phase: 'Revise', schema: DONE }).then(r => r && ({ bars: [a, b], ...r }))))).filter(Boolean)

phase('Seams')
const seams = await agent(`${READ}
The sections in ${W}/duo/sections/ were just revised in parallel after this feedback: ${args.feedback}
Assemble and check the whole piece:
  cd ${ROOT} && .venv-mir/bin/python pipeline/duo_build.py work/${NAME}      (with audio, a few minutes)
  ${CHECK('--all')} --quiet
  ${CHECK('--loudness')}
Then read the last two bars of each section and the first two of the next, in all three staves: the violin's
register and phrasing, the piano's figure, dynamics and pedal must join (a new section whose harmony changes must
start with \\sustainOff\\sustainOn when the pedal was down), and the level must not jump at a seam unless the record
itself does there. Fix the joins by editing the section files (only near the seams), rebuild and recheck
until clean. Return what you changed.`,
  { label: 'seams', phase: 'Seams' })
return { revised: done.map(d => `${d.bars.join('-')}: ${d.check} | ${d.changed}`), seams }
