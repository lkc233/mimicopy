export const meta = {
  name: 'duo-arrange',
  description: 'A language model arranges the transcribed song for violin and piano in the song\'s own style (violin = the singer, piano = the band): plan, write each section, review, revise',
  whenToUse: 'After the transcription is accepted (score/score.json). args: {root, name, sections: <pipeline/duo_build.py --sections>}',
  phases: [
    { title: 'Plan', detail: 'one agent reads the whole song: what the record plays bar by bar, and what violin and piano take of it' },
    { title: 'Write', detail: 'one agent per section writes the LilyPond (violin, right hand, left hand) until tools/duo_check.py is clean' },
    { title: 'Review', detail: 'a duo who know the original record read the assembled piece: faithfulness to its sound, seams, balance, playability' },
    { title: 'Revise', detail: 'one agent per section the reviewers flagged rewrites it' },
  ],
}

// Run from Claude Code: Workflow({scriptPath: "<root>/pipeline/llm/duo_arrange.js",
//   args: {root: "<repo>", name: "<song>", sections: <output of pipeline/duo_build.py work/<song> --sections>}})
// then: .venv-mir/bin/python pipeline/duo_build.py work/<song>   (scores, MIDI, audio, compare.mp3)
const ROOT = args.root
const NAME = args.name
const W = `${ROOT}/work/${NAME}`
const pad = n => String(n).padStart(3, '0')
const file = (a, b) => `${W}/duo/sections/${pad(a)}-${pad(b)}.ly`
const CHECK = f => `cd ${ROOT} && .venv-mir/bin/python tools/duo_check.py work/${NAME} ${f}`
const READ = `Read ${ROOT}/pipeline/llm/duo_guide.md and ${ROOT}/pipeline/llm/piano_guide.md first (what the arrangement must be and how to write it; ` +
  `the piano guide's rules hold for the piano part). ` +
  `The song is ${W}/score/score.txt (header explains the notation; bar by bar: chords, each part's notes as slot:pitch/length, lyrics); ` +
  `${W}/score/score.json has the same data as JSON. Listening to audio is not possible: the transcription is your score.`

phase('Plan')
const SEC = {
  type: 'object',
  properties: {
    first: { type: 'integer' }, last: { type: 'integer' },
    role: { type: 'string', description: 'what this passage is in the form, and which occurrence (e.g. "chorus, 2nd time")' },
    band: { type: 'string', description: 'what the RECORD plays here, read from score.txt bar by bar: the voice (where it sings, harmony vocals), the lead lines, which band parts, where each enters or drops out (e.g. "bars 2-4 guitar_R arpeggio alone, guitar_L from 3, drums from 5, bass only from 8"), how full and loud it is' },
    character: { type: 'string', description: 'tempo/character words and dynamic range' },
    tune: { type: 'string', description: 'who plays the tune or lead line in which bars (the violin where the voice sings; where the voice rests, the violin only for a lead line of the record, else the piano), and the violin\'s octave relative to the voice (the same all song unless the record changes it)' },
    violin: { type: 'string', description: 'where the violin rests, and any double stop (only with a harmony vocal of the record) or other gesture (only one the record has); normally none' },
    accompaniment: { type: 'string', description: 'the piano figure, which band part it comes from (only parts playing in these bars), and its register relative to the violin' },
    inner: { type: 'string', description: 'counter-melodies / harmony vocals / riffs kept, and by whom' },
    seams: { type: 'string', description: 'how it takes over from the previous section and hands over to the next (register, dynamic, figure, who enters)' },
  },
  required: ['first', 'last', 'role', 'band', 'character', 'tune', 'violin', 'accompaniment', 'inner', 'seams'],
}
const PLAN = {
  type: 'object',
  properties: {
    form: { type: 'string', description: 'the song\'s form as you read it from the notes (which bars repeat which), regardless of the section labels' },
    style: { type: 'string', description: "the song's character and style in a few words, and what writing for violin and piano fits it (and what does not)" },
    concept: { type: 'string', description: "the arc of the arrangement, which is the record's own arc: where it is thin, where the band builds up, where it is fullest, how it ends; the violin's octave" },
    sections: { type: 'array', items: SEC, description: 'exactly the given bar ranges, in order' },
  },
  required: ['form', 'style', 'concept', 'sections'],
}
const plan = await agent(`${READ}
You plan an arrangement of the whole song for violin and piano: the record with the singer replaced by the violin and the band by the piano. Read the ENTIRE score.txt carefully: find the form (verses, choruses, their repeats and variations, the instrumental hooks and lead lines, where harmony vocals and counter-lines are), then name the song's style, and for every passage write down what the record plays there bar by bar (the voice, the lead lines, which band parts, where each enters and drops out, how full it is). The duo follows that: the violin plays the vocal line in one octave all song (unless the record changes it) and rests where the record has no voice or lead line; the piano plays only the parts the record has (no bass before the bass enters), thin where the record is thin, fullest where it is fullest; no showpiece writing for either instrument that the record does not call for. Be concrete: name registers, figures, which original part each layer comes from.
The passages are fixed (bar ranges with the analyser's labels, which may be wrong): ${JSON.stringify(args.sections)}
Do not write any files.`, { label: 'plan', phase: 'Plan', schema: PLAN })
log(plan.concept)

phase('Write')
const DONE = {
  type: 'object',
  properties: {
    file: { type: 'string' },
    check: { type: 'string', description: 'the summary line of the last duo_check run' },
    deliberate: { type: 'array', items: { type: 'string' }, description: 'reported items you left on purpose, with the reason' },
    notes: { type: 'string', description: 'what you wrote, in two sentences, and anything the reviewers should know' },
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
2. Write ${file(s.first, s.last)} in the format of the duo guide (blocks VN, RH, LH): complete bars ${s.first}–${s.last}, one-to-one with the song.
3. Run: ${CHECK(file(s.first, s.last))}
   Fix every compile warning, every missing melody note, every hands and violin problem; judge the rest. Repeat until clean.
4. Read your music once more against the bars of score.txt: does the violin play the singer's line (and only a lead line where nobody sings), bowed like the singer sings — one syllable per bow, a slur only over one syllable's notes? does every piano layer come from a part that plays in that bar, as thin or as full as the band there, without showpiece writing? does the piano leave the violin room? is every note comfortable to play?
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
YOU ARE THE REVIEWERS: a violinist and a pianist who know the original record well and judge whether the duo sounds like it. The sections have been written; assemble and check them:
  cd ${ROOT} && .venv-mir/bin/python pipeline/duo_build.py work/${NAME} --no-audio      (writes ${W}/duo/duo.ly, duo.pdf, violin.pdf)
  ${CHECK('--all')} --quiet
Then read ${W}/duo/duo.ly from beginning to end against the plan and score.txt. Judge:
- seams between sections (register, figure, dynamic, pedal; who enters and who stops; no bar lost or doubled);
- faithfulness to the record: is the violin the singer (the vocal line, in one octave unless the record changes it, resting where nobody sings unless it takes a lead line of the record)? does the piano play only what the band plays in each bar (no bass before the bass enters, thin where the band is thin)? is everything in the song's style, without showpiece writing the record does not have? is it fullest exactly where the record is?
- the tune: always recognisable, singing, phrased like the singer? bowed one syllable per bow (no slur over two syllables, over a rest or a breath)? harmony faithful?
- balance: does the piano leave the violin room (register, density, no unison doubling)?
- idiom and playability: comfortable for good amateur players (bowing, stops, shifts; the piano's hands)?
List only the sections that need rewriting, with precise instructions. Do not edit files yourself.
PLAN: ${JSON.stringify(plan)}
WRITERS' NOTES: ${JSON.stringify(written)}`, { label: 'review', phase: 'Review', schema: REVIEW })
log(review.overall)

phase('Revise')
const revised = (await parallel(review.revise.map(r => () => {
  const i = plan.sections.findIndex(s => s.first === r.first)
  if (i < 0) return null
  return writeOne(plan.sections[i], i, `THIS IS A REVISION. ${file(r.first, r.last)} exists: read it first, then rewrite it following the reviewers: ${r.what}
Also read the end of the previous section file and the start of the next one in ${W}/duo/sections/ so that the seams join.`)
}))).filter(Boolean)

return { form: plan.form, concept: plan.concept, written: written.length, review: review.overall,
  revised: review.revise.map(r => `${r.first}-${r.last}: ${r.what}`), revised_ok: revised.length }
