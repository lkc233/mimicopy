export const meta = {
  name: 'inventory',
  description: 'A language model decides the instrumentation of the song (how many instruments, which, from which stem and channel, in which bars) from the measurements, and writes work/<name>/inventory.json + inventory.txt and the listening files',
  whenToUse: 'After pipeline/run.py has run the steps inv_tags and inv_measure (inventory/measure.json exists). args: {root, name, review = true, per_review = 3}',
  phases: [
    { title: 'Prepare', detail: 'check that measure.json exists; keep the previous inventory.json as inventory/prev.json' },
    { title: 'Draft', detail: 'one agent reads the whole evidence sheet and writes inventory/draft.json' },
    { title: 'Review', detail: 'one agent per 2-3 sections checks entries, bars, missing instruments and leakage, writes inventory/review_<i>-<j>.json' },
    { title: 'Merge', detail: 'one agent merges draft and reviews into inventory/merged.json (ids, aliases, heard and "## 配器" kept)' },
    { title: 'Check', detail: 'tools/inv_check.py --txt on merged.json (writes inventory.txt); on failure Merge again, at most 2 rounds; only a merged.json that passes becomes inventory.json' },
    { title: 'Listen', detail: 'tools/inv_listen.py writes inventory/listen.mp3, listen.txt and residual_<stem>.mp3' },
  ],
}

// Run from Claude Code: Workflow({scriptPath: "<root>/pipeline/llm/inventory.js", args: {root: "<repo>", name: "<song>"}})
// before it: pipeline/run.py <audio> --name <song> --until inv   (or --steps inv_tags,inv_measure on a song that ran)
// Contract: docs/INVENTORY.md. Song-independent: everything song-specific comes from work/<name>/.
// Nothing waits for a listener: corrections by ear go into "## 配器" of ear_checks.md and a rerun of this workflow.
const ROOT = args.root
const NAME = args.name
const REVIEW = args.review !== false
const PER = Math.max(2, Math.min(3, args.per_review || 3))   // the contract: 2 or 3 sections per review agent
const W = `${ROOT}/work/${NAME}`
const INV = `${W}/inventory`
const PY = `cd ${ROOT} && .venv-mir/bin/python`
const SHEET = `${PY} tools/inv_sheet.py work/${NAME}`
const CHECK = f => `${PY} tools/inv_check.py work/${NAME}${f ? ' ' + f : ''}`
const LISTEN = `${PY} tools/inv_listen.py work/${NAME}`
const DRAFT = `work/${NAME}/inventory/draft.json`
const MERGED_FILE = `work/${NAME}/inventory/merged.json`   // becomes inventory.json only when the check passes:
// score.py reads inventory.json and the next run's Prepare makes it prev.json (whose ids bind), so a failing one never lands
const SHA = `sha1sum ${INV}/measure.json`
const READ = `First read ${ROOT}/pipeline/llm/inventory_guide.md (how to judge the instrumentation from the measurements), ` +
  `${ROOT}/docs/INVENTORY.md section 5 (the binding format of inventory.json and of the "## 配器" lines), ` +
  `the vocabulary ${ROOT}/pipeline/inventory_vocab.json (the only instrument names allowed; "unlisted" + nearest otherwise), ` +
  `the section "## 配器" of ${W}/ear_checks.md if it exists (lines a listener confirmed for this song: ground truth, never edit that file), ` +
  `and ${INV}/prev.json if it exists (the previous inventory: keep its ids, copy its heard:true tracks exactly). ` +
  `Nobody can listen: decide from the printed evidence, and turn what it does not decide into listen questions or uncertain entries. ` +
  `Evidence sheet: ${SHEET}  (per section; also --sec <i> <j>, --all, --full; --src <source id> --bars <a> <b> for one source bar by bar; ` +
  `--cross [--min 0.7] for the cross-source table; --sources for the list of sources). Do not read measure.json itself: it is large; the sheet prints it.`

phase('Prepare')
const PREP = {
  type: 'object',
  properties: {
    measure: { type: 'boolean', description: 'inventory/measure.json exists' },
    prev: { type: 'boolean', description: 'inventory.json existed and was copied to inventory/prev.json' },
    ear: { type: 'integer', description: 'number of non-empty, non-comment lines in the "## 配器" section of ear_checks.md (0 if none)' },
    header: { type: 'string', description: 'the first line printed by the evidence sheet' },
  },
  required: ['measure', 'prev', 'ear', 'header'],
}
const prep = await agent(`Do exactly this, in ${ROOT}, and nothing else:
1. If ${INV}/measure.json does not exist, stop and return measure=false.
2. If ${W}/inventory.json exists, copy it to ${INV}/prev.json (overwrite). Otherwise leave any existing prev.json as it is and return prev=false.
3. Delete ${INV}/draft.json, ${INV}/merged.json and ${INV}/review_*.json if they exist (outputs of an earlier run of this workflow). Delete nothing else.
4. Count the lines of the "## 配器" section of ${W}/ear_checks.md (from that heading to the next "## " heading; skip blank lines and lines that are only a # comment).
5. Run: ${SHEET} | head -1   and return that line as header.`, { label: 'prepare', phase: 'Prepare', schema: PREP, effort: 'low' })
if (!prep || !prep.measure) {
  const msg = `inventory/measure.json missing: run  cd ${ROOT} && .venv-mir/bin/python pipeline/run.py <audio> --name ${NAME} --steps inv_tags,inv_measure  first`
  log(`ERROR ${msg}`)
  return { error: msg }
}
log(prep.header)

phase('Draft')
const SECS = {
  type: 'array', description: 'every section of the sheet, in order, exactly as its block headers print them',
  items: { type: 'object', properties: {
    i: { type: 'integer', description: 'the section index (the number after "s" in the block header)' },
    name: { type: 'string' }, bars: { type: 'array', items: { type: 'integer' }, description: '[first, last]' },
  }, required: ['i', 'name', 'bars'] },
}
const DRAFTED = {
  type: 'object',
  properties: {
    sections: SECS,
    count: { type: 'integer', description: 'number of tracks in the draft' },
    remarks: { type: 'string', description: 'the instrumentation in two or three sentences; doubtful points for the reviewers' },
    check: { type: 'string', description: 'the SUMMARY line of the last inv_check run on the draft' },
  },
  required: ['sections', 'count', 'remarks', 'check'],
}
const draft = await agent(`${READ}
YOU WRITE THE DRAFT INVENTORY of the whole song.
1. Print the whole sheet (${SHEET}), the cross table (${SHEET} --cross) and the sources (${SHEET} --sources).
   Read every section block. Print --src <id> --bars <a> <b> wherever you need the bar where an instrument enters or
   stops, or a stereo stem's L and R bar by bar; --full where range and polyphony matter; --all to see the quiet sources.
2. Decide, following the guide: the instruments (tracks), each one's sources (stem, channel, bars, main/also), the
   split_by_bars kind of every stereo stem a track claims, residue, absent, uncertain, the sung parts (vocals).
   Satisfy every "## 配器" line and keep every heard:true track of prev.json exactly.
3. Write ${INV}/draft.json in the inventory.json format (docs/INVENTORY.md section 5); measure_sha = the hash printed by: ${SHA}
4. Run: ${CHECK(DRAFT)}
   and fix the draft until no ERR is left (WARNs: fix or explain in why).
Write only ${INV}/draft.json. Return the sections exactly as the sheet prints them.`, { label: 'draft', phase: 'Draft', schema: DRAFTED })
if (!draft) return { error: 'the draft agent returned nothing' }
log(`draft: ${draft.count} tracks; ${draft.check}`)
log(draft.remarks)

phase('Review')
const S = draft.sections
let n = Math.ceil(S.length / PER)
if (S.length >= 2 && S.length / n < 2) n = Math.floor(S.length / 2)   // no group of 1 section, unless the song has only one
const groups = !REVIEW || !S.length ? [] : Array.from({ length: n }, (_, k) =>
  S.slice(Math.floor(k * S.length / n), Math.floor((k + 1) * S.length / n))).filter(g => g.length)
const ISSUES = {
  type: 'object',
  properties: { issues: { type: 'array', items: { type: 'object', properties: {
    kind: { type: 'string', enum: ['missing', 'leak', 'bars', 'merge', 'split', 'name', 'stereo'] },
    track: { type: 'string', description: 'the draft track id concerned, or "" for a missing instrument' },
    src: { type: 'string', description: 'the source id (e.g. other.R) the issue is about' },
    bars: { type: 'array', items: { type: 'array', items: { type: 'integer' } }, description: 'bar ranges [[a, b], ...]' },
    evidence: { type: 'string', description: 'columns and values from the sheet that show it' },
    proposal: { type: 'string', description: 'what to change in the inventory' },
  }, required: ['kind', 'track', 'src', 'bars', 'evidence', 'proposal'] } } },
  required: ['issues'],
}
const reviewFile = g => `${INV}/review_${g[0].i}-${g[g.length - 1].i}.json`
const reviews = (await parallel(groups.map(g => () => {
  const a = g[0], b = g[g.length - 1]
  return agent(`${READ}
YOU REVIEW THE DRAFT INVENTORY ${INV}/draft.json for sections ${g.map(s => `s${s.i} ${s.name} b${s.bars[0]}-${s.bars[1]}`).join(', ')}.
The drafter said: ${draft.remarks}
1. Read the draft. Print ${SHEET} --sec ${a.i} ${b.i}  (and with --all, --full), the cross table for these sections
   (${SHEET} --cross), and ${SHEET} --src <id> --bars ${a.bars[0]} ${b.bars[1]} for every source that is loud here.
2. Check, following the guide, in YOUR bars only: does every loud source have the right claim (missing instrument,
   or leakage taken for an instrument: leak)? do each track's bars start and stop where the source does (bars)?
   are two tracks one instrument across stems (merge), or one track two instruments (split)? is the name the one the
   evidence supports, or a confusable neighbour (name)? is the stereo kind right per bar range (stereo)?
   "## 配器" lines and heard:true tracks are right by definition: report a conflict with them only as a draft error.
3. Write ${reviewFile(g)} as {"issues": [...]} (the same issues you return; [] when the draft is right here).
Write nothing else.`, { label: `review s${a.i}-s${b.i}`, phase: 'Review', schema: ISSUES })
    .then(r => r && { file: reviewFile(g), sections: g.map(s => s.i), n: r.issues.length })
}))).filter(Boolean)
if (reviews.length < groups.length) log(`WARNING: ${groups.length - reviews.length} review(s) returned nothing`)
log(`reviews: ${reviews.map(r => `${r.file.split('/').pop()} ${r.n} issue(s)`).join(', ') || 'none'}`)

phase('Merge')
const MERGED = {
  type: 'object',
  properties: {
    count: { type: 'integer' },
    applied: { type: 'array', items: { type: 'string' }, description: 'review issues applied, one line each' },
    rejected: { type: 'array', items: { type: 'string' }, description: 'review issues not applied, with the reason' },
    uncertain: { type: 'array', items: { type: 'string' }, description: 'the uncertain list of inventory.json' },
  },
  required: ['count', 'applied', 'rejected', 'uncertain'],
}
const merge = errs => agent(`${READ}
YOU WRITE THE FINAL INVENTORY ${ROOT}/${MERGED_FILE} (it becomes inventory.json once the check passes).
Inputs: the draft ${INV}/draft.json; the reviews ${reviews.map(r => r.file).join(' ') || '(none)'}; "## 配器"; prev.json.
${errs ? `THIS IS A FIX ROUND. ${ROOT}/${MERGED_FILE} exists: start from it. The check reported:\n${errs.join('\n')}\nFix every ERR (see the guide, section 10) and change nothing else.\n` : ''}1. Start from the draft. For every review issue, print the evidence it names (${SHEET} --src <id> --bars <a> <b>,
   --sec, --cross) and decide: apply it when the evidence supports it, reject it otherwise (say why).
2. Make the ids consistent: every id of prev.json is kept (or listed in the aliases of the track that took it over);
   aliases list the existing part names each track continues (part names in ${W}/score/score.txt, directories
   ${W}/notes/*_llm); heard:true tracks of prev.json are copied exactly (only aliases may grow); every "## 配器" line holds.
3. Write ${ROOT}/${MERGED_FILE}; measure_sha = the hash printed by: ${SHA}
4. Run: ${CHECK(MERGED_FILE)}   and fix until no ERR is left.
Do not write inventory.txt (the Check step generates it) nor inventory.json (the Check step moves merged.json there).
Write only ${ROOT}/${MERGED_FILE}.`,
  { label: errs ? 'merge (fix)' : 'merge', phase: 'Merge', schema: MERGED })
let merged = await merge(null)

phase('Check')
const CHECKED = {
  type: 'object',
  properties: {
    summary: { type: 'string', description: 'the SUMMARY line, verbatim' },
    errors: { type: 'array', items: { type: 'string' }, description: 'every ERR line, verbatim' },
  },
  required: ['summary', 'errors'],
}
const check = round => agent(`Run exactly: ${CHECK(MERGED_FILE + ' --txt')}
If and only if its SUMMARY line says OK (no ERR line), then run exactly: mv ${ROOT}/${MERGED_FILE} ${W}/inventory.json
Return the SUMMARY line and every line starting with "ERR", verbatim. Change no other file.`,
  { label: `check ${round}`, phase: 'Check', schema: CHECKED, effort: 'low' })
let checked = await check(1)
let ok = checked && / OK /.test(checked.summary) && !checked.errors.length
if (!ok) {
  log(`check 1: ${checked ? checked.summary : 'no answer'}`)
  merged = (await merge(checked ? checked.errors : ['(the check returned nothing: run it yourself)'])) || merged
  checked = await check(2)
  ok = checked && / OK /.test(checked.summary) && !checked.errors.length
}
const summary = checked ? checked.summary : 'SUMMARY missing'
log(summary)
if (!ok) return { count: merged && merged.count, check: summary, errors: checked ? checked.errors : [],
  uncertain: merged ? merged.uncertain : [], listen: [], reviews: reviews.length,
  status: `FAIL after 2 check rounds: ${MERGED_FILE} kept for inspection, inventory.json left as it was` }

phase('Listen')
const LISTENED = {
  type: 'object',
  properties: {
    last: { type: 'string', description: 'the last line inv_listen.py printed' },
    q: { type: 'array', items: { type: 'string' }, description: 'every line of inventory.txt starting with "Q", verbatim' },
    first: { type: 'string', description: 'the first line of inventory.txt' },
  },
  required: ['last', 'q', 'first'],
}
const heard = await agent(`Run exactly: ${LISTEN}
Then read ${W}/inventory.txt. Return the last line the tool printed, the first line of inventory.txt and every line of
inventory.txt that starts with "Q", verbatim. Change no file.`, { label: 'listen', phase: 'Listen', schema: LISTENED, effort: 'low' })
if (heard) log(`${heard.first}\n${heard.last}`)

return { count: merged && merged.count, check: summary, uncertain: merged ? merged.uncertain : [],
  listen: heard ? heard.q : [], reviews: reviews.length, inventory: heard ? heard.first : '',
  listen_tool: heard ? heard.last : 'inv_listen returned nothing' }
