export const meta = {
  name: 'piano-arrange',
  description: 'A language model arranges the transcribed song for solo piano in the song\'s own style: plan the whole piece, write each section, review the whole, revise',
  whenToUse: 'After the transcription is accepted (score/score.json). args: {root, name, sections: <pipeline/piano_build.py --sections>}',
  phases: [
    { title: 'Plan', detail: 'one agent reads the whole song and plans form, arc and texture of every section' },
    { title: 'Write', detail: 'one agent per section writes the LilyPond and fixes it until tools/piano_check.py is clean' },
    { title: 'Review', detail: 'a critic who knows the original record reads the assembled piece: faithfulness to its sound, seams, playability' },
    { title: 'Revise', detail: 'one agent per section the critic flagged rewrites it' },
  ],
}

// Run from Claude Code: Workflow({scriptPath: "<root>/pipeline/llm/piano_arrange.js",
//   args: {root: "<repo>", name: "<song>", sections: <output of pipeline/piano_build.py work/<song> --sections>}})
// then: .venv-mir/bin/python pipeline/piano_build.py work/<song>   (PDF, MIDI, audio, compare.mp3)
const ROOT = args.root
const NAME = args.name
const W = `${ROOT}/work/${NAME}`
const pad = n => String(n).padStart(3, '0')
const file = (a, b) => `${W}/piano/sections/${pad(a)}-${pad(b)}.ly`
const CHECK = f => `cd ${ROOT} && .venv-mir/bin/python tools/piano_check.py work/${NAME} ${f}`
const READ = `Read ${ROOT}/pipeline/llm/piano_guide.md first (what the arrangement must be and how to write it). ` +
  `The song is ${W}/score/score.txt (header explains the notation; bar by bar: chords, each part's notes as slot:pitch/length, lyrics); ` +
  `${W}/score/score.json has the same data as JSON. Listening to audio is not possible: the transcription is your score.`

phase('Plan')
const SEC = {
  type: 'object',
  properties: {
    first: { type: 'integer' }, last: { type: 'integer' },
    role: { type: 'string', description: 'what this passage is in the form, and which occurrence (e.g. "chorus, 2nd time")' },
    band: { type: 'string', description: 'what the RECORD plays here, read from score.txt bar by bar: which parts, where each enters or drops out (e.g. "bars 2-4 guitar_R arpeggio alone, guitar_L from 3, drums from 5, bass only from 8"), how full and loud it is' },
    character: { type: 'string', description: 'tempo/character words and dynamic range' },
    melody: { type: 'string', description: 'where the tune lies: hand, register, doubling, ornaments' },
    accompaniment: { type: 'string', description: 'the figure, and which original part it comes from' },
    inner: { type: 'string', description: 'counter-melodies / harmony vocals / riffs kept, and how' },
    devices: { type: 'string', description: 'special piano writing (a fill, an octave lift...) and the gesture of the record that justifies it; normally none' },
    seams: { type: 'string', description: 'how it takes over from the previous section and hands over to the next (register, dynamic, figure)' },
  },
  required: ['first', 'last', 'role', 'band', 'character', 'melody', 'accompaniment', 'inner', 'devices', 'seams'],
}
const PLAN = {
  type: 'object',
  properties: {
    form: { type: 'string', description: 'the song\'s form as you read it from the notes (which bars repeat which), regardless of the section labels' },
    style: { type: 'string', description: "the song's character and style in a few words, and what piano writing fits it (and what does not)" },
    concept: { type: 'string', description: "the arc of the arrangement, which is the record's own arc: where it is thin, where the band builds up, where it is fullest, how it ends" },
    sections: { type: 'array', items: SEC, description: 'exactly the given bar ranges, in order' },
  },
  required: ['form', 'style', 'concept', 'sections'],
}
const plan = await agent(`${READ}
You plan a solo-piano arrangement of the whole song. Read the ENTIRE score.txt carefully: find the form (verses, choruses, their repeats and variations, the instrumental hooks, where harmony vocals and counter-lines are), then name the song's style, and for every passage write down what the record plays there bar by bar (which parts, where each enters and drops out, how full it is). The piano follows that: no part the record does not have (no bass before the bass enters), thin where the record is thin, fullest where the record is fullest, and no showpiece writing the record does not call for. Be concrete: name registers, figures, which original part each layer comes from.
The passages are fixed (bar ranges with the analyser's labels, which may be wrong): ${JSON.stringify(args.sections)}
Do not write any files.`, { label: 'plan', phase: 'Plan', schema: PLAN })
log(plan.concept)

phase('Write')
const DONE = {
  type: 'object',
  properties: {
    file: { type: 'string' },
    check: { type: 'string', description: 'the summary line of the last piano_check run' },
    deliberate: { type: 'array', items: { type: 'string' }, description: 'reported items you left on purpose, with the reason' },
    notes: { type: 'string', description: 'what you wrote, in two sentences, and anything the reviewer should know' },
  },
  required: ['file', 'check', 'deliberate', 'notes'],
}
const writeOne = (s, i, extra) => agent(`${READ}
THE PLAN of the whole arrangement (form, concept, every section):
${JSON.stringify(plan)}

YOUR SECTION: bars ${s.first}–${s.last} (section ${i + 1} of ${plan.sections.length}). Its treatment: ${JSON.stringify(s)}
Previous section: ${JSON.stringify(plan.sections[i - 1] || 'none (the piece begins)')}
Next section: ${JSON.stringify(plan.sections[i + 1] || 'none (the piece ends; you may add a short coda after the last bar)')}
${extra || ''}
1. Print bars ${Math.max(1, s.first - 1)}–${s.last + 1} of score.txt and study them: the melody (vocal), harmony vocals, chords, bass, the other parts.
2. Write ${file(s.first, s.last)} in the format of the guide: complete bars ${s.first}–${s.last}, one-to-one with the song.
3. Run: ${CHECK(file(s.first, s.last))}
   Fix every compile warning, every missing melody note and every hands problem; judge the rest. Repeat until clean.
4. Read your music once more against the bars of score.txt: does every layer come from a part that plays in that bar? is it as thin or as full as the band there, in the song's style, without showpiece writing? does the tune sing? is it comfortable to play?
Write only your own section file.`, { label: `bars ${s.first}-${s.last}`, phase: 'Write', schema: DONE })
const written = (await parallel(plan.sections.map((s, i) => () => writeOne(s, i)))).filter(Boolean)
if (written.length < plan.sections.length) log(`WARNING: ${plan.sections.length - written.length} section(s) not written`)

phase('Review')
const REVIEW = {
  type: 'object',
  properties: {
    overall: { type: 'string', description: 'your judgement of the piece as a whole' },
    revise: { type: 'array', items: { type: 'object', properties: {
      first: { type: 'integer' }, last: { type: 'integer' },
      what: { type: 'string', description: 'concrete instructions: bars, what is wrong, what to do instead' },
    }, required: ['first', 'last', 'what'] }, description: 'sections that must be rewritten (use the plan\'s bar ranges); empty if none' },
  },
  required: ['overall', 'revise'],
}
const review = await agent(`${READ}
YOU ARE THE REVIEWER: a pianist who knows the original record well and judges whether the piano version sounds like it. The sections have been written; assemble and check them:
  cd ${ROOT} && .venv-mir/bin/python pipeline/piano_build.py work/${NAME} --no-audio      (writes ${W}/piano/piano.ly and piano.pdf)
  ${CHECK('--all')} --quiet
Then read ${W}/piano/piano.ly from beginning to end against the plan and score.txt. Judge:
- seams between sections (register, figure, dynamic, pedal continuity; no bar lost or doubled);
- faithfulness to the record: does the piano play only what the band plays in each bar (no bass before the bass enters, thin where the band is thin)? is it in the song's style, without showpiece writing (runs, tremolo, octave melody, ff) the record does not have? is it fullest exactly where the record is?
- the tune: always recognisable and singing? harmony faithful?
- idiom and playability: comfortable for a good amateur pianist?
List only the sections that need rewriting, with precise instructions. Do not edit files yourself.
PLAN: ${JSON.stringify(plan)}
WRITERS' NOTES: ${JSON.stringify(written)}`, { label: 'review', phase: 'Review', schema: REVIEW })
log(review.overall)

phase('Revise')
const revised = (await parallel(review.revise.map(r => () => {
  const i = plan.sections.findIndex(s => s.first === r.first)
  if (i < 0) return null
  return writeOne(plan.sections[i], i, `THIS IS A REVISION. ${file(r.first, r.last)} exists: read it first, then rewrite it following the reviewer: ${r.what}
Also read the end of the previous section file and the start of the next one in ${W}/piano/sections/ so that the seams join.`)
}))).filter(Boolean)

return { form: plan.form, concept: plan.concept, written: written.length, review: review.overall,
  revised: review.revise.map(r => `${r.first}-${r.last}: ${r.what}`), revised_ok: revised.length }
