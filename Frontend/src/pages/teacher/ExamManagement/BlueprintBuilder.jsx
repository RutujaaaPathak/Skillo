import { useEffect, useMemo, useState } from 'react'
import { Icon } from '../../../components/TeacherShell.jsx'
import { teacherService } from '../../../services/teacherService.js'
import { syllabusService } from '../../../services/syllabusService.js'
import AIGenerateModal from './AIGenerateModal.jsx'

const DIFFICULTIES = [['', 'Any'], ['easy', 'Easy'], ['medium', 'Medium'], ['hard', 'Hard']]
const TYPES = [['', 'Any'], ['mcq', 'MCQ'], ['short_answer', 'Short answer'], ['long_answer', 'Long answer']]
const TYPE_NAME = Object.fromEntries(TYPES.slice(1))
// Compact controls for the table (the shared .input is too roomy for it).
const FIELD = 'w-full h-9 px-2 text-sm bg-surface-container-lowest border border-outline-variant rounded-lg focus:outline-none focus:border-secondary-container focus:ring-2 focus:ring-secondary-container/20'
const OUTLINE = 'px-md py-sm border border-outline-variant rounded-lg text-sm font-bold text-on-surface-variant hover:bg-surface-container-high whitespace-nowrap disabled:opacity-50'

let nextKey = 1
const newRow = (over = {}) => ({ key: nextKey++, topic: '', difficulty: '', question_type: '', count: 1, marks: '', ...over })

// Same matching as the server: case, punctuation and a plural "s" don't matter.
function normalize(text) {
  return (text || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim().split(' ').filter(Boolean)
    .map(w => (w.length > 3 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0, -1) : w)).join(' ')
}

function matches(row, c) {
  return (!row.topic || normalize(row.topic) === normalize(c.topic))
    && (!row.difficulty || row.difficulty === c.difficulty)
    && (!row.question_type || row.question_type === c.question_type)
}

function describe(row) {
  const parts = [row.topic || 'Any topic']
  if (row.difficulty) parts.push(row.difficulty)
  if (row.question_type) parts.push(TYPE_NAME[row.question_type])
  return parts.join(', ')
}

const toRequestRows = rows => rows.map(({ topic, difficulty, question_type, count, marks }) => ({
  topic, difficulty, question_type, count: Number(count) || 1, marks: marks === '' ? null : Number(marks),
}))

/**
 * Build the paper from a pattern: "3 easy MCQs on Photosynthesis, 2 marks
 * each" and so on. The questions are picked from the teacher's bank; the
 * teacher checks them, picks again if they like, and uses them.
 */
export default function BlueprintBuilder({ subject, totalMarks, chosenCount, onUse, onQuestionsAdded, onBack }) {
  const [rows, setRows] = useState(() => [newRow()])
  const [reload, setReload] = useState(0)
  const [bank, setBank] = useState({ key: null, counts: [], syllabus: [] })
  const [saved, setSaved] = useState([])
  const [savedId, setSavedId] = useState('')
  const [saveName, setSaveName] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const [seed, setSeed] = useState(() => Math.floor(Math.random() * 1e9))
  const [picking, setPicking] = useState(false)
  const [generateFor, setGenerateFor] = useState(null)

  const bankKey = `${subject}|${reload}`
  const loadingBank = bank.key !== bankKey

  useEffect(() => {
    let live = true
    Promise.all([
      teacherService.getBlueprintBank(subject).catch(() => []),
      subject ? syllabusService.list(subject).catch(() => []) : Promise.resolve([]),
    ]).then(([counts, syllabus]) => {
      if (live) setBank({ key: bankKey, counts: Array.isArray(counts) ? counts : [], syllabus: Array.isArray(syllabus) ? syllabus : [] })
    })
    return () => { live = false }
  }, [subject, bankKey])

  useEffect(() => {
    teacherService.getBlueprints().then(list => setSaved(Array.isArray(list) ? list : [])).catch(() => setSaved([]))
  }, [])

  // Topics the teacher can choose: the bank's, and the syllabus's even when
  // the bank has nothing for them yet.
  const topics = useMemo(() => {
    const byKey = new Map()
    for (const c of bank.counts) {
      const k = normalize(c.topic)
      const t = byKey.get(k) || { topic: c.topic, count: 0 }
      t.count += c.count
      byKey.set(k, t)
    }
    for (const s of bank.syllabus) {
      const k = normalize(s.topic)
      if (k && !byKey.has(k)) byKey.set(k, { topic: s.topic, count: 0 })
    }
    return [...byKey.values()].sort((a, b) => a.topic.localeCompare(b.topic))
  }, [bank])

  const available = row => bank.counts.filter(c => matches(row, c)).reduce((s, c) => s + c.count, 0)
  const plannedQuestions = rows.reduce((s, r) => s + (Number(r.count) || 0), 0)
  const allMarksSet = rows.every(r => r.marks !== '')
  const plannedMarks = rows.reduce((s, r) => s + (Number(r.count) || 0) * (Number(r.marks) || 0), 0)

  function edit(key, field, value) {
    setRows(prev => prev.map(r => (r.key === key ? { ...r, [field]: value } : r)))
    setResult(null)
    setNotice('')
  }

  function removeRow(key) {
    setRows(prev => (prev.length > 1 ? prev.filter(r => r.key !== key) : prev))
    setResult(null)
  }

  function addEveryTopic() {
    const have = new Set(rows.map(r => normalize(r.topic)))
    const add = topics.filter(t => t.count > 0 && !have.has(normalize(t.topic))).map(t => newRow({ topic: t.topic }))
    // A single untouched row is replaced rather than kept as "any topic".
    const blank = r => !r.topic && !r.difficulty && !r.question_type && Number(r.count) === 1 && r.marks === ''
    setRows(prev => [...(prev.length === 1 && blank(prev[0]) && add.length ? [] : prev), ...add])
    setResult(null)
  }

  async function pick(nextSeed = seed) {
    setPicking(true)
    setError('')
    try {
      const res = await teacherService.pickBlueprint({ subject: subject || null, rows: toRequestRows(rows), seed: nextSeed })
      setSeed(nextSeed)
      setResult(res)
    } catch (err) {
      setError(err?.message || 'The questions could not be picked.')
    } finally {
      setPicking(false)
    }
  }

  function loadSaved(id) {
    setSavedId(id)
    const b = saved.find(x => String(x.id) === String(id))
    if (!b) return
    setRows(b.rows.map(r => newRow({ topic: r.topic || '', difficulty: r.difficulty || '', question_type: r.question_type || '', count: r.count, marks: r.marks ?? '' })))
    setSaveName(b.name)
    setResult(null)
    setNotice(`Loaded “${b.name}”.`)
  }

  async function save() {
    const name = saveName.trim()
    if (!name) { setError('Give the blueprint a name to save it.'); return }
    setError('')
    try {
      const b = await teacherService.saveBlueprint({ name, subject: subject || null, rows: toRequestRows(rows) })
      setSaved(prev => [...prev.filter(x => x.id !== b.id), b].sort((a, c) => a.name.localeCompare(c.name)))
      setSavedId(String(b.id))
      setNotice(`Saved “${b.name}”. You can use it again for your next exam.`)
    } catch (err) {
      setError(err?.message || 'The blueprint could not be saved.')
    }
  }

  async function removeSaved() {
    const b = saved.find(x => String(x.id) === String(savedId))
    if (!b || !window.confirm(`Delete the saved blueprint “${b.name}”? The exams made from it are not changed.`)) return
    try {
      await teacherService.deleteBlueprint(b.id)
      setSaved(prev => prev.filter(x => x.id !== b.id))
      setSavedId('')
      setNotice(`Deleted “${b.name}”.`)
    } catch (err) {
      setError(err?.message || 'The blueprint could not be deleted.')
    }
  }

  function generated(created) {
    onQuestionsAdded?.(Array.isArray(created) ? created : [])
    setGenerateFor(null)
    setReload(n => n + 1)
    if (result) pick(seed)
  }

  const rowResult = i => result?.rows.find(r => r.row === i)
  const marksTone = result && result.total_marks !== totalMarks

  return (
    <div className="card p-lg">
      <div className="flex items-start justify-between gap-md mb-md">
        <div>
          <h3 className="text-xl font-bold text-primary">Build from a blueprint</h3>
          <p className="text-sm text-on-surface-variant mt-xs max-w-2xl">
            Say how many questions you want of each topic and difficulty. Questions are picked from your {subject ? <b>{subject}</b> : ''} bank, the ones not used in an exam yet first.
          </p>
        </div>
        <button type="button" onClick={onBack} className="text-sm text-secondary font-bold hover:underline shrink-0">Back to choices</button>
      </div>

      {saved.length > 0 && (
        <div className="flex items-center gap-sm mb-md flex-wrap">
          <label htmlFor="bp-saved" className="text-sm text-on-surface-variant">Start from a saved blueprint</label>
          <select id="bp-saved" value={savedId} onChange={e => loadSaved(e.target.value)} className={`${FIELD} w-auto min-w-48`}>
            <option value="">Choose...</option>
            {saved.map(b => <option key={b.id} value={b.id}>{b.name}{b.subject ? ` (${b.subject})` : ''}</option>)}
          </select>
          {savedId && (
            <button type="button" onClick={removeSaved} className="text-xs font-bold text-on-surface-variant hover:text-error">Delete it</button>
          )}
        </div>
      )}

      <div className="border border-outline-variant rounded-xl overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-surface-container-low text-left text-xs text-on-surface-variant">
            <tr>
              <th className="px-sm py-sm font-bold">Topic</th>
              <th className="px-sm py-sm font-bold">Difficulty</th>
              <th className="px-sm py-sm font-bold">Type</th>
              <th className="px-sm py-sm font-bold w-20">Questions</th>
              <th className="px-sm py-sm font-bold w-24">Marks each</th>
              <th className="px-sm py-sm font-bold">In your bank</th>
              <th className="w-8"><span className="sr-only">Remove</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-outline-variant">
            {rows.map((row, i) => {
              const have = available(row)
              const wanted = Number(row.count) || 0
              const res = rowResult(i)
              const short = res ? res.short : Math.max(0, wanted - have)
              return (
                <tr key={row.key} className="align-top">
                  <td className="px-sm py-sm min-w-44">
                    <select aria-label={`Topic for row ${i + 1}`} value={row.topic} onChange={e => edit(row.key, 'topic', e.target.value)} className={FIELD}>
                      <option value="">Any topic</option>
                      {row.topic && !topics.some(t => normalize(t.topic) === normalize(row.topic)) && <option value={row.topic}>{row.topic}</option>}
                      {topics.map(t => <option key={t.topic} value={t.topic}>{t.topic} ({t.count})</option>)}
                    </select>
                  </td>
                  <td className="px-sm py-sm">
                    <select aria-label={`Difficulty for row ${i + 1}`} value={row.difficulty} onChange={e => edit(row.key, 'difficulty', e.target.value)} className={FIELD}>
                      {DIFFICULTIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  </td>
                  <td className="px-sm py-sm">
                    <select aria-label={`Type for row ${i + 1}`} value={row.question_type} onChange={e => edit(row.key, 'question_type', e.target.value)} className={FIELD}>
                      {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  </td>
                  <td className="px-sm py-sm">
                    <input type="number" min="1" max="200" aria-label={`Number of questions for row ${i + 1}`} value={row.count} onChange={e => edit(row.key, 'count', Math.max(1, Math.min(200, parseInt(e.target.value) || 1)))} className={`${FIELD} text-center`} />
                  </td>
                  <td className="px-sm py-sm">
                    <input type="number" min="1" max="100" placeholder="As set" aria-label={`Marks for each question in row ${i + 1}`} value={row.marks} onChange={e => edit(row.key, 'marks', e.target.value === '' ? '' : Math.max(1, Math.min(100, parseInt(e.target.value) || 1)))} className={`${FIELD} text-center`} />
                  </td>
                  <td className="px-sm py-sm text-xs min-w-32">
                    {loadingBank ? (
                      <span className="text-on-surface-variant">Checking...</span>
                    ) : short > 0 ? (
                      <div className="space-y-1">
                        <p className="flex items-center gap-1 font-bold text-error">
                          <Icon className="text-sm">warning</Icon>
                          {have === 0 ? 'None in your bank' : `Only ${have} in your bank`}
                        </p>
                        <button type="button" onClick={() => setGenerateFor({ row, count: short })} aria-label={`Generate ${short} more questions: ${describe(row)}`} className="font-bold text-secondary hover:underline">
                          Generate {short} more
                        </button>
                      </div>
                    ) : (
                      <p className="flex items-center gap-1 text-on-surface-variant">
                        <Icon className="text-sm text-tertiary">check_circle</Icon>
                        {res ? `${res.picked} picked of ${have}` : `${have} available`}
                      </p>
                    )}
                  </td>
                  <td className="py-sm pr-sm">
                    <button type="button" onClick={() => removeRow(row.key)} disabled={rows.length === 1} aria-label={`Remove row ${i + 1}`} className="p-1 rounded-md text-on-surface-variant hover:text-error hover:bg-error/10 disabled:opacity-30 disabled:hover:bg-transparent">
                      <Icon className="text-base">close</Icon>
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between gap-md mt-sm flex-wrap">
        <div className="flex items-center gap-md">
          <button type="button" onClick={() => { setRows(prev => [...prev, newRow()]); setResult(null) }} className="text-sm font-bold text-secondary hover:underline flex items-center gap-1">
            <Icon className="text-base">add</Icon>Add a row
          </button>
          {topics.some(t => t.count > 0) && (
            <button type="button" onClick={addEveryTopic} className="text-sm font-bold text-secondary hover:underline">One row for every topic</button>
          )}
        </div>
        <p className="text-sm text-on-surface-variant">
          {plannedQuestions} question{plannedQuestions === 1 ? '' : 's'}
          {allMarksSet && <>, {plannedMarks} of {totalMarks} marks</>}
        </p>
      </div>

      <div className="flex items-center justify-between gap-md mt-md pt-md border-t border-outline-variant flex-wrap">
        <div className="flex items-center gap-sm">
          <input value={saveName} onChange={e => setSaveName(e.target.value)} placeholder="Name, e.g. Unit test pattern" aria-label="Blueprint name" className={`${FIELD} w-56`} maxLength={120} />
          <button type="button" onClick={save} className={OUTLINE}>Save blueprint</button>
        </div>
        <button type="button" onClick={() => pick(seed)} disabled={picking} className="btn-primary px-lg py-sm">
          {picking ? 'Picking...' : result ? 'Pick again with these rows' : 'Pick questions'}
        </button>
      </div>

      {notice && <p className="text-sm text-on-surface-variant mt-sm" role="status">{notice}</p>}
      {error && <p className="text-sm font-bold text-error mt-sm" role="alert">{error}</p>}

      {result && (
        <div className="mt-lg">
          <div className="flex items-start justify-between gap-md mb-sm flex-wrap">
            <div>
              <h4 className="text-lg font-bold text-primary">
                {result.total_questions} question{result.total_questions === 1 ? '' : 's'} picked, {result.total_marks} mark{result.total_marks === 1 ? '' : 's'}
              </h4>
              {marksTone && (
                <p className="text-sm text-error">The exam's total is {totalMarks} marks. Change the marks in the rows, or the total on step 2.</p>
              )}
              {result.reused > 0 && (
                <p className="text-sm text-on-surface-variant">{result.reused} of these were already in one of your exams. There weren't enough unused questions.</p>
              )}
            </div>
            <button type="button" onClick={() => pick(Math.floor(Math.random() * 1e9))} disabled={picking} className={`${OUTLINE} flex items-center gap-1`}>
              <Icon className="text-base">shuffle</Icon>Pick different questions
            </button>
          </div>

          {result.total_questions === 0 ? (
            <p className="text-sm text-on-surface-variant border border-dashed border-outline rounded-xl p-lg text-center">
              No questions in your bank match these rows. Generate some, or change the rows.
            </p>
          ) : (
            <ol className="divide-y divide-outline-variant border border-outline-variant rounded-lg">
              {result.questions.map((q, i) => (
                <li key={q.id} className="flex items-center gap-md px-md py-sm">
                  <span className="text-xs font-bold text-on-surface-variant w-6 shrink-0">{i + 1}.</span>
                  <div className="flex-1 min-w-0">
                    <p className="text-sm text-on-surface truncate">{q.question_text}</p>
                    <p className="text-[11px] text-on-surface-variant">
                      {q.topic} • {q.difficulty} • {TYPE_NAME[q.question_type] || q.question_type}
                      {q.times_used > 0 && <> • used in {q.times_used} exam{q.times_used === 1 ? '' : 's'}</>}
                    </p>
                  </div>
                  <span className="text-xs text-on-surface-variant shrink-0">{q.marks} mark{q.marks === 1 ? '' : 's'}</span>
                </li>
              ))}
            </ol>
          )}

          {result.total_questions > 0 && (
            <div className="flex items-center justify-end gap-md mt-md flex-wrap">
              {chosenCount > 0 && (
                <p className="text-xs text-on-surface-variant">This replaces the {chosenCount} question{chosenCount === 1 ? '' : 's'} already in this exam.</p>
              )}
              <button type="button" onClick={() => onUse(result.questions)} className="btn-primary px-lg py-sm">
                Use these {result.total_questions} questions
              </button>
            </div>
          )}
        </div>
      )}

      {generateFor && (
        <AIGenerateModal
          initial={{
            subject: subject || '',
            topic: generateFor.row.topic || '',
            difficulties: [generateFor.row.difficulty || 'medium'],
            question_types: [generateFor.row.question_type || 'mcq'],
            count: Math.min(20, generateFor.count),
            marks: Number(generateFor.row.marks) || 1,
          }}
          onClose={() => setGenerateFor(null)}
          onSaved={generated}
        />
      )}
    </div>
  )
}
