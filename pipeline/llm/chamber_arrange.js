export const meta = {
  name: 'chamber-arrange',
  description: 'A language model arranges the transcribed song for strings and piano (piano trio, quartet, quintet) in the song\'s own style: plan the casting and the distribution, write each section, review, revise',
  whenToUse: 'After the transcription is accepted (score/score.json). args: {root, name, sections: <pipeline/chamber_build.py --sections>, ensemble: ["VN1","VN2","VA","VC"] (default; the piano is always there), mode: "free" for a piece of the arranger on the song (chamber_free.md; default: the record played by the ensemble), wishes: "optional words of the person who ordered it"}. A trial: add only: [[first, last], ...] to write just those sections (no review); the result holds the plan, then run again with resumeFromRunId, first: <the same list> and without only: the plan and the trial sections come from the cache, the rest is written and all is reviewed (or pass the plan back as args.plan)',
  phases: [
    { title: 'Plan', detail: 'one agent reads the whole song: what the record plays bar by bar, who sings which passage, where each part of the record goes' },
    { title: 'Write', detail: 'one agent per section writes the LilyPond (one block per staff) until tools/chamber_check.py is clean' },
    { title: 'Review', detail: 'the ensemble reads the assembled piece: faithfulness to the record, the parts as lines, balance, seams, playability' },
    { title: 'Revise', detail: 'one agent per section the reviewers flagged rewrites it' },
  ],
}

// Run from Claude Code: Workflow({scriptPath: "<root>/pipeline/llm/chamber_arrange.js",
//   args: {root: "<repo>", name: "<song>", sections: <output of pipeline/chamber_build.py work/<song> --sections>}})
// then: .venv-mir/bin/python pipeline/chamber_build.py work/<song>   (score, parts, MIDI, audio, compare.mp3)
const ROOT = args.root
const NAME = args.name
const W = `${ROOT}/work/${NAME}`
const STR = args.ensemble || ['VN1', 'VN2', 'VA', 'VC']
const TAGS = [...STR, 'RH', 'LH']
const FULL = { VN: 'violin', VN1: 'first violin', VN2: 'second violin', VA: 'viola', VC: 'cello' }
const ENS = `${STR.map(t => FULL[t]).join(', ')} and piano`
const FREE = args.mode === 'free'
const WISH = args.wishes ? `\nThe person who ordered the arrangement says: ${args.wishes}\n` : ''
const pad = n => String(n).padStart(3, '0')
const file = (a, b) => `${W}/chamber/sections/${pad(a)}-${pad(b)}.ly`
const CHECK = f => `cd ${ROOT} && .venv-mir/bin/python tools/chamber_check.py work/${NAME} ${f}${FREE ? ' --free' : ''}`
const READ = `Read ${ROOT}/pipeline/llm/chamber_guide.md first, then ${ROOT}/pipeline/llm/duo_guide.md and ${ROOT}/pipeline/llm/piano_guide.md ` +
  `(what the arrangement must be and how to write it; the chamber guide comes first where they differ). ` +
  (FREE ? `THIS IS A FREE ARRANGEMENT: read ${ROOT}/pipeline/llm/chamber_free.md after the chamber guide; it decides wherever it differs from the three guides (the arranger's own contribution is wanted). ` : '') +
  `The ensemble: ${ENS}; professional players. Blocks of a section file, in this order: ${TAGS.join(', ')}. ` +
  `The song is ${W}/score/score.txt (header explains the notation; bar by bar: chords, each part's notes as slot:pitch/length, lyrics); ` +
  `${W}/score/score.json has the same data as JSON. Listening to audio is not possible: the transcription is your score.${WISH}`

phase('Plan')
const SEC = {
  type: 'object',
  properties: {
    first: { type: 'integer' }, last: { type: 'integer' },
    role: { type: 'string', description: 'what this passage is in the form, and which occurrence (e.g. "chorus, 2nd time"); which earlier passage it repeats, if any' },
    record: { type: 'string', description: 'what the RECORD plays here, read from score.txt bar by bar: the voice (where it sings and rests), each instrumental part (in which bars it plays, its register, its figure, how many voices the strings have), how full and loud it is' },
    character: { type: 'string', description: 'tempo/character words and dynamic range' },
    tune: { type: 'string', description: 'who sings in which bars and in which octave against the voice; who has the lead where nobody sings (the record\'s lead line and the instrument that takes it)' },
    strings: { type: 'string', description: 'for each string instrument: which voice of the record it takes in which bars (top line, inner voice, bass), where it rests, which voice of the record is dropped while one instrument sings and why that one' },
    piano: { type: 'string', description: 'the piano\'s figure and register in each hand, taken from the record\'s piano; where it has the lead; where it rests' },
    own: { type: 'string', description: 'free arrangement only: the arranger\'s own contribution in this passage (the one idea: a counter-melody and its source in the song, a dialogue, a new texture, a harmonic enrichment, a link) and how it differs from the other statements of this passage; "-" in a faithful arrangement' },
    seams: { type: 'string', description: 'how it takes over from the previous section and hands over to the next (who enters, who stops, register, dynamic)' },
  },
  required: ['first', 'last', 'role', 'record', 'character', 'tune', 'strings', 'piano', 'own', 'seams'],
}
const PLAN = {
  type: 'object',
  properties: {
    form: { type: 'string', description: 'the song\'s form as you read it from the notes (which bars repeat which), regardless of the section labels' },
    style: { type: 'string', description: 'the song\'s character and style in a few words, and what writing for this ensemble fits it (and what does not)' },
    concept: { type: 'string', description: 'the arc of the arrangement, which is the record\'s own arc: where it is thin, where the strings enter, where it is fullest, how it ends; the casting of the tune over the whole form and why' },
    sections: { type: 'array', items: SEC, description: 'exactly the given bar ranges, in order' },
  },
  required: ['form', 'style', 'concept', 'sections'],
}
const plan = args.plan || await agent(`${READ}
You plan an arrangement of the whole song for ${ENS}: ${FREE ? 'the song re-thought for this ensemble (chamber_free.md), by an arranger with ideas of their own and the taste to keep them in the song\'s character' : 'the record, played by this ensemble, written as a professional arranger writes chamber music'}. Read the ENTIRE score.txt carefully: find the form (verses, choruses, their repeats and variations, the instrumental passages), name the song's style, and for every passage write down what the record plays there bar by bar. Then decide, for the whole form at once:
- the casting of the tune: which string instrument sings each passage and in which octave, so that the colours follow the record's arc and returns of a passage stay consistent;
- the distribution: which voice of the record's strings each instrument takes (as a line it can keep for the passage), what is dropped while one instrument sings, where the strings rest because the record has none;
- the piano: ${FREE ? 'its role in each passage (the record\'s figure, a figure of its own, the tune, an answer to the strings, silence)' : 'the record\'s piano, as it is played'}.
${FREE ? 'And the development: what each return of a verse or chorus adds that the earlier one held back, the one idea of every passage and the material of the song it is made from, where the scoring is barest and where everything comes together. Keep a list of the song\'s motifs (bars, notes) that the counter-lines and links are made from, in the concept.' : 'Nothing is added that the record does not have.'} Be concrete: name bars, registers, figures, which original part each line comes from.
The passages are fixed (bar ranges with the analyser's labels, which may be wrong): ${JSON.stringify(args.sections)}
Do not write any files.`, { label: 'plan', phase: 'Plan', schema: PLAN })
if (!plan) return { error: 'no plan' }
log(plan.concept)

phase('Write')
const DONE = {
  type: 'object',
  properties: {
    file: { type: 'string' },
    check: { type: 'string', description: 'the summary lines of the last chamber_check run (problems, melody, tune carried by, record kept)' },
    deliberate: { type: 'array', items: { type: 'string' }, description: 'reported items you left on purpose, with the reason' },
    notes: { type: 'string', description: 'what you wrote, in two or three sentences; what you corrected in the transcription; anything the reviewers should know' },
  },
  required: ['file', 'check', 'deliberate', 'notes'],
}
const writeOne = (s, i, extra) => agent(`${READ}
THE PLAN of the whole arrangement (form, concept, every section):
${JSON.stringify(plan)}

YOUR SECTION: bars ${s.first}–${s.last} (section ${i + 1} of ${plan.sections.length}). Its treatment: ${JSON.stringify(s)}
${extra || ''}
1. Print bars ${Math.max(1, s.first - 2)}–${s.last + 2} of score.txt and study them: the voice, the chords, every voice of the record's strings, the piano's two hands. If this passage repeats an earlier one (see the plan), print that one too and compare: what they share is the passage, what differs once is probably the transcription.
2. Write ${file(s.first, s.last)} in the format of the chamber guide (blocks ${TAGS.join(', ')}): complete bars ${s.first}–${s.last}, one-to-one with the song.
3. Run: ${CHECK(file(s.first, s.last))}
   Fix every compile warning, every missing melody note, every unplayable item; judge the rest against the record. Repeat until clean.
4. Read each string part once more ALONE, as its player would: is it a line (does it connect, does it breathe, does it lie well), is every entry marked with a dynamic, is the bowing written (slurs, ties, articulation), are the rests whole-bar rests? Then read the score vertically: is the singer heard (register, dynamics, nobody a second away), is the bass clear, is the spacing open at the bottom? ${FREE ? 'Is the idea of this passage heard clearly, one at a time, and made from the song? Is the tune never lost?' : 'Does every note come from the record?'}
Write only your own section file.`, { label: `bars ${s.first}-${s.last}`, phase: 'Write', schema: DONE })
const todo = plan.sections.map((s, i) => [s, i]).filter(([s]) => !args.only || args.only.some(o => o[0] === s.first))
// args.first: sections to write first (with resumeFromRunId after a trial of exactly these, they come from the cache)
if (args.first) todo.sort((x, y) => args.first.some(o => o[0] === y[0].first) - args.first.some(o => o[0] === x[0].first))
const written = (await parallel(todo.map(([s, i]) => () => writeOne(s, i)))).filter(Boolean)
if (written.length < todo.length) log(`WARNING: ${todo.length - written.length} section(s) not written`)
if (args.only) return { plan, written }

phase('Review')
const REVIEW = {
  type: 'object',
  properties: {
    overall: { type: 'string', description: 'your judgement of the piece as a whole' },
    revise: { type: 'array', items: { type: 'object', properties: {
      first: { type: 'integer' }, last: { type: 'integer' },
      what: { type: 'string', description: 'concrete instructions: bars, instrument, what is wrong, what to do instead' },
    }, required: ['first', 'last', 'what'] }, description: 'sections that must be rewritten (use the plan\'s bar ranges); empty if none' },
  },
  required: ['overall', 'revise'],
}
const review = await agent(`${READ}
YOU ARE THE REVIEWERS: the players of a professional ensemble (${ENS}) who know the original record well, reading a new arrangement before deciding to play it. The sections have been written; assemble and check them:
  cd ${ROOT} && .venv-mir/bin/python pipeline/chamber_build.py work/${NAME} --no-audio      (writes ${W}/chamber/chamber.ly, chamber.pdf and the parts)
  ${CHECK('--all')} --quiet
Then read ${W}/chamber/chamber.ly from beginning to end, each string part as its player (the part alone, across the section seams), then the score against the plan and score.txt. Judge:
- each part as a line: does it connect across the seams (register, voice, dynamic, clef), or does it change voice, jump or stop without reason where two section files meet? is the bowing written and consistent between sections?
- ${FREE ? 'the arrangement as a piece: is the song always recognisable (tune, harmony, form, character)? does each passage have one clear idea made from the song, and does the whole develop from return to return towards the last chorus? is anything crowded, arbitrary, out of style or merely difficult? is anything dull where an idea was planned?' : 'faithfulness to the record: the record\'s strings at pitch (top line and bass kept), the record\'s piano as played, strings resting where the record has none, nothing invented, fullest exactly where the record is'};
- the tune: the casting as planned, consistent between returns of a passage, always heard, bowed one syllable per bow;
- balance and spacing: room for the singer, a clear bass, no thick middle, no accidental unison doubling;
- playability and marking for professional players: ranges, double stops, dynamics at every entry, rests.
List only the sections that need rewriting, with precise instructions per instrument. Do not edit files yourself.
PLAN: ${JSON.stringify(plan)}
WRITERS' NOTES: ${JSON.stringify(written)}`, { label: 'review', phase: 'Review', schema: REVIEW })
if (!review) return { form: plan.form, concept: plan.concept, written: written.length, review: 'review failed' }
log(review.overall)

phase('Revise')
const revised = (await parallel(review.revise.map(r => () => {
  const i = plan.sections.findIndex(s => s.first === r.first)
  if (i < 0) return null
  return writeOne(plan.sections[i], i, `THIS IS A REVISION. ${file(plan.sections[i].first, plan.sections[i].last)} exists: read it first, then rewrite it following the reviewers: ${r.what}
Also read the end of the previous section file and the start of the next one in ${W}/chamber/sections/ so that every part joins across the seams.`)
}))).filter(Boolean)

return { form: plan.form, concept: plan.concept, casting: plan.sections.map(s => `${s.first}-${s.last}: ${s.tune}`), written: written.length,
  review: review.overall, revised: review.revise.map(r => `${r.first}-${r.last}: ${r.what}`), revised_ok: revised.length }
