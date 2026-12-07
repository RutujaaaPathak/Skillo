import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import TeacherShell, { Icon } from '../../../components/TeacherShell.jsx'
import { teacherService } from '../../../services/teacherService.js'

// Marking written answers: one question at a time across every student,
// which is quicker and fairer than marking paper by paper.

const VERDICT = {
  exact: { label: 'Matches the model answer', cls: 'bg-tertiary-fixed text-on-tertiary-container' },
  likely: { label: 'Has all key words', cls: 'bg-tertiary-fixed text-on-tertiary-container' },
  unsure: { label: 'Needs your judgement', cls: 'bg-secondary-fixed text-on-secondary-fixed' },
  blank: { label: 'Left blank', cls: 'bg-surface-container-high text-on-surface-variant' },
}

const fmt = (n) => (n == null ? '—' : Number.isInteger(n) ? String(n) : n.toFixed(1))

function markSteps(max) {
  const step = max <= 5 ? 0.5 : 1
  if (max > 20) return null
  const steps = []
  for (let v = 0; v <= max + 1e-9; v += step) steps.push(Math.round(v * 2) / 2)
  return steps
}

function isTyping(el) {
  return el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.isContentEditable)
}

// The portal opens this page as /teacher/evaluation?id=<examId>.
function examIdFromUrl() {
  const id = Number(new URLSearchParams(window.location.search).get('id'))
  return Number.isInteger(id) && id > 0 ? id : null
}

export default function AnswerEvaluation({ page, setPage }) {
  const [exams, setExams] = useState(null)
  const [chosenExamId, setChosenExamId] = useState(examIdFromUrl)
  const [detail, setDetail] = useState(null)
  const [chosenQuestionId, setChosenQuestionId] = useState(null)
  // Answers for one question, tagged with the exam and question they belong to.
  const [loaded, setLoaded] = useState({ key: null, answers: [] })
  const [queue, setQueue] = useState({ key: null, ids: [], filter: 'todo' })
  const [index, setIndex] = useState(0)
  const [hideNames, setHideNames] = useState(() => localStorage.getItem('marking_hide_names') === '1')
  const [saving, setSaving] = useState(false)
  const [loadError, setLoadError] = useState('')

  // ── Loading ──
  const loadExams = useCallback(() => teacherService.getMarkingExams()
    .then(list => { setExams(list); return list })
    .catch(err => { setLoadError(err.message || 'Could not load exams.'); setExams([]); return [] }), [])
  useEffect(() => { loadExams() }, [loadExams])

  const examId = chosenExamId ?? exams?.[0]?.exam_id ?? null

  const loadDetail = useCallback((id) => teacherService.getMarkingExam(id)
    .then(d => setDetail(d))
    .catch(err => setLoadError(err.message || 'Could not load this exam.')), [])
  useEffect(() => { if (examId) loadDetail(examId) }, [examId, loadDetail])

  const detailReady = !!detail && detail.exam_id === examId
  const questions = detailReady ? detail.questions : []
  const firstToMark = questions.find(q => q.to_mark > 0) || questions[0]
  const questionId = questions.some(q => q.question_id === chosenQuestionId) ? chosenQuestionId : (firstToMark?.question_id ?? null)
  const question = questions.find(q => q.question_id === questionId) || null
  const key = examId && questionId ? `${examId}:${questionId}` : null

  useEffect(() => {
    if (!key) return
    const [eid, qid] = key.split(':').map(Number)
    let cancelled = false
    teacherService.getMarkingAnswers(eid, qid)
      .then(res => {
        if (cancelled) return
        // Stay on this question once it is open, even after its last
        // answer is marked; the teacher moves on from the finish panel.
        setChosenQuestionId(qid)
        setLoaded({ key, answers: res.answers })
        // Nothing left to mark: show every answer instead of an empty list.
        const filter = res.answers.some(a => a.to_mark) ? 'todo' : 'all'
        setQueue({ key, filter, ids: res.answers.filter(a => filter === 'all' || a.to_mark).map(a => a.answer_id) })
        setIndex(0)
      })
      .catch(err => { if (!cancelled) setLoadError(err.message || 'Could not load answers.') })
    return () => { cancelled = true }
  }, [key])

  const ready = loaded.key === key && queue.key === key
  const answers = useMemo(() => (ready ? loaded.answers : []), [ready, loaded.answers])
  const ids = ready ? queue.ids : []
  const filter = queue.filter
  const byId = useMemo(() => Object.fromEntries(answers.map(a => [a.answer_id, a])), [answers])
  const current = ids.length && index < ids.length ? byId[ids[index]] : null
  const finished = ids.length > 0 && index >= ids.length

  // Stable anonymous labels: same student, same label, on every question.
  const paperLabel = useMemo(() => {
    const sids = [...new Set(answers.map(a => a.student_id))].sort((a, b) => a - b)
    return Object.fromEntries(sids.map((id, i) => [id, `Paper ${i + 1}`]))
  }, [answers])

  const switchFilter = (which) => {
    setQueue({ key, filter: which, ids: answers.filter(a => which === 'all' || a.to_mark).map(a => a.answer_id) })
    setIndex(0)
  }
  const chooseExam = (id) => { setChosenExamId(id); setChosenQuestionId(null) }
  const toggleNames = () => {
    setHideNames(v => {
      localStorage.setItem('marking_hide_names', v ? '0' : '1')
      return !v
    })
  }

  // ── Saving ──
  const submitMark = useCallback(async (answerId, marks, comment) => {
    setSaving(true)
    try {
      const res = await teacherService.markAnswer(answerId, marks, comment)
      setLoaded(prev => ({ ...prev, answers: prev.answers.map(a => (a.answer_id === res.answer.answer_id ? res.answer : a)) }))
      loadDetail(examId)
      loadExams()
      return null
    } catch (err) {
      return err.message || 'Could not save this mark.'
    } finally {
      setSaving(false)
    }
  }, [examId, loadDetail, loadExams])

  const goPrev = useCallback(() => setIndex(i => Math.max(i - 1, 0)), [])
  const goNext = useCallback(() => setIndex(i => Math.min(i + 1, ids.length)), [ids.length])

  const nextQuestion = questions.find(q => q.question_id !== questionId && q.to_mark > 0)
  const exam = exams?.find(e => e.exam_id === examId)

  // ── Render ──
  return (
    <TeacherShell page={page} setPage={setPage} title="Marking">
      <div className="flex flex-wrap justify-between items-end gap-md mb-lg">
        <div>
          <h1 className="text-4xl font-extrabold text-primary">Marking</h1>
          <p className="text-on-surface-variant">Mark written answers one question at a time. Scores update as you save.</p>
        </div>
        {exams?.length > 0 && (
          <label className="flex flex-col gap-xs text-xs font-bold text-on-surface-variant">
            Exam
            <select value={examId ?? ''} onChange={e => chooseExam(Number(e.target.value))} className="input h-10 min-w-[16rem]">
              {exams.map(e => (
                <option key={e.exam_id} value={e.exam_id}>
                  {e.title} — {e.to_mark > 0 ? `${e.to_mark} to mark` : 'all marked'}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {loadError && (
        <p role="alert" className="card p-md mb-md text-error font-bold">{loadError}</p>
      )}

      {exams === null ? (
        <p className="text-on-surface-variant py-xl text-center" role="status">Loading exams...</p>
      ) : exams.length === 0 ? (
        <div className="card p-xl text-center max-w-xl mx-auto">
          <Icon className="text-5xl text-on-surface-variant">task_alt</Icon>
          <h2 className="text-xl font-bold text-primary mt-md">Nothing to mark</h2>
          <p className="text-on-surface-variant mt-xs">
            Written answers appear here once students submit an exam with short or long answer questions.
            Multiple-choice questions are marked automatically.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-[16rem_1fr] gap-gutter items-start">
          {/* Questions */}
          <nav aria-label="Written questions" className="card p-sm lg:sticky lg:top-24">
            <p className="px-sm pt-xs pb-sm text-xs font-bold text-on-surface-variant">
              {exam ? `${exam.submitted_count} paper${exam.submitted_count === 1 ? '' : 's'} submitted` : ' '}
            </p>
            {!detailReady ? (
              <p className="px-sm py-md text-sm text-on-surface-variant">Loading questions...</p>
            ) : questions.map(q => {
              const active = q.question_id === questionId
              return (
                <button
                  key={q.question_id}
                  onClick={() => setChosenQuestionId(q.question_id)}
                  aria-current={active ? 'true' : undefined}
                  className={`w-full text-left px-sm py-sm rounded-lg mb-xs ${active ? 'bg-surface-container-high' : 'hover:bg-surface-container-low'}`}
                >
                  <div className="flex items-center justify-between gap-sm">
                    <span className="font-bold text-primary">Q{q.number}</span>
                    {q.to_mark > 0
                      ? <span className="pill bg-secondary-fixed text-on-secondary-fixed text-xs">{q.to_mark} to mark</span>
                      : <span className="pill bg-tertiary-fixed text-on-tertiary-container text-xs">Done</span>}
                  </div>
                  <p className="text-xs text-on-surface-variant mt-xs line-clamp-2">{q.question_text}</p>
                </button>
              )
            })}
          </nav>

          <div className="space-y-gutter min-w-0">
            {question && (
              <section className="card p-md">
                <div className="flex flex-wrap items-start justify-between gap-sm">
                  <h2 className="text-lg font-bold text-primary">Q{question.number}. {question.question_text}</h2>
                  <span className="pill bg-primary-fixed text-primary">Out of {fmt(question.max_marks)}</span>
                </div>
                <div className="mt-md grid md:grid-cols-2 gap-md">
                  <div className="rounded-lg bg-surface-container-low p-sm">
                    <p className="text-xs font-bold text-on-surface-variant">Model answer</p>
                    <p className="mt-xs text-on-surface whitespace-pre-wrap">{question.model_answer || 'No model answer saved for this question.'}</p>
                  </div>
                  {question.explanation && (
                    <div className="rounded-lg bg-surface-container-low p-sm">
                      <p className="text-xs font-bold text-on-surface-variant">Marking notes</p>
                      <p className="mt-xs text-on-surface whitespace-pre-wrap">{question.explanation}</p>
                    </div>
                  )}
                </div>
              </section>
            )}

            {question && (
              <div className="flex flex-wrap items-center justify-between gap-sm">
                <div className="inline-flex rounded-lg border border-outline-variant overflow-hidden" role="group" aria-label="Which answers">
                  {[['todo', `To mark (${question.to_mark})`], ['all', `All answers (${question.answered})`]].map(([key, label]) => (
                    <button key={key} onClick={() => switchFilter(key)} aria-pressed={filter === key}
                      className={`px-md py-xs text-sm font-bold ${filter === key ? 'bg-primary text-on-primary' : 'bg-surface-container-lowest text-on-surface-variant hover:bg-surface-container-low'}`}>
                      {label}
                    </button>
                  ))}
                </div>
                <label className="flex items-center gap-xs text-sm text-on-surface-variant cursor-pointer">
                  <input type="checkbox" checked={hideNames} onChange={toggleNames} />
                  Hide student names
                </label>
              </div>
            )}

            {question && ready && ids.length === 0 && answers.length > 0 && (
              <div className="card p-lg text-center">
                <p className="font-bold text-primary">No answers to mark here.</p>
                <button onClick={() => switchFilter('all')} className="btn-secondary px-md py-sm mt-md">Show all answers</button>
              </div>
            )}

            {question && !ready && !loadError && (
              <p className="text-on-surface-variant" role="status">Loading answers...</p>
            )}

            {finished && (
              <div className="card p-lg text-center">
                <Icon className="text-5xl text-on-tertiary-container">task_alt</Icon>
                <h2 className="text-xl font-bold text-primary mt-sm">
                  {question.to_mark === 0 ? `Q${question.number} is fully marked` : `You reached the end of this list`}
                </h2>
                <p className="text-on-surface-variant mt-xs">
                  {question.marked} of {question.answered} answers marked by you
                  {question.marked < question.answered ? '; the rest keep the automatic mark.' : '.'}
                </p>
                <div className="flex flex-wrap justify-center gap-sm mt-md">
                  <button onClick={() => setIndex(0)} className="btn-secondary px-md py-sm">Go back through them</button>
                  {nextQuestion && (
                    <button onClick={() => setChosenQuestionId(nextQuestion.question_id)} className="btn-primary px-md py-sm">
                      Next question: Q{nextQuestion.number}
                    </button>
                  )}
                </div>
              </div>
            )}

            {current && question && (
              <AnswerCard
                key={current.answer_id}
                answer={current}
                question={question}
                label={hideNames ? paperLabel[current.student_id] : `${current.student_name}${current.roll_number ? ` · ${current.roll_number}` : ''}`}
                position={`${index + 1} of ${ids.length}`}
                saving={saving}
                onSubmit={submitMark}
                onPrev={goPrev}
                onNext={goNext}
                canPrev={index > 0}
              />
            )}
          </div>
        </div>
      )}
    </TeacherShell>
  )
}

function Highlighted({ text, words }) {
  if (!text) return <span className="italic text-on-surface-variant">No answer written.</span>
  const keys = new Set(words)
  const parts = text.split(/(\b[A-Za-z0-9]+\b)/)
  return parts.map((p, i) => (keys.has(p.toLowerCase())
    ? <mark key={i} className="bg-tertiary-fixed text-on-tertiary-container rounded px-0.5">{p}</mark>
    : <span key={i}>{p}</span>))
}

function AnswerCard({ answer, question, label, position, saving, onSubmit, onPrev, onNext, canPrev }) {
  const [draft, setDraft] = useState({ marks: answer.teacher_marks ?? '', comment: answer.teacher_comment ?? '' })
  const [error, setError] = useState('')
  const max = question.max_marks

  const onSave = useCallback(async () => {
    if (saving) return
    if (draft.marks === '' || draft.marks === null || Number.isNaN(Number(draft.marks))) {
      setError('Choose a mark first.')
      return
    }
    const value = Number(draft.marks)
    if (value < 0 || value > max) {
      setError(`Marks must be between 0 and ${fmt(max)}.`)
      return
    }
    setError('')
    const problem = await onSubmit(answer.answer_id, value, draft.comment)
    if (problem) setError(problem)
    else onNext()
  }, [saving, draft, max, onSubmit, answer.answer_id, onNext])

  const onClear = async () => {
    const problem = await onSubmit(answer.answer_id, null, null)
    if (problem) setError(problem)
    else setDraft({ marks: '', comment: '' })
  }

  // Keyboard: digits set the mark, H adds a half, S takes the suggestion,
  // Enter saves and moves on, arrows move between answers.
  const saveRef = useRef(onSave)
  useEffect(() => { saveRef.current = onSave }, [onSave])
  useEffect(() => {
    const onKey = (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'Enter' && e.target?.tagName === 'TEXTAREA' && !e.shiftKey) {
        e.preventDefault()
        saveRef.current()
        return
      }
      if (isTyping(e.target)) return
      if (/^[0-9]$/.test(e.key) && Number(e.key) <= max) {
        setDraft(d => ({ ...d, marks: Number(e.key) }))
      } else if (e.key === 'h' || e.key === '.') {
        setDraft(d => {
          const v = Number(d.marks || 0) + 0.5
          return v <= max ? { ...d, marks: v } : d
        })
      } else if (e.key === 's') {
        setDraft(d => ({ ...d, marks: answer.suggested_marks }))
      } else if (e.key === 'Enter' && e.target?.tagName !== 'BUTTON') {
        e.preventDefault()
        saveRef.current()
      } else if (e.key === 'ArrowRight') {
        onNext()
      } else if (e.key === 'ArrowLeft') {
        onPrev()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [max, answer.suggested_marks, onNext, onPrev])

  const verdict = VERDICT[answer.auto_verdict] || VERDICT.unsure
  const steps = markSteps(question.max_marks)
  const marked = answer.teacher_marks != null

  return (
    <section className="card p-md" aria-label={`Answer from ${label}`}>
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <div className="flex items-center gap-sm">
          <Icon className="text-primary">person</Icon>
          <span className="font-bold text-primary">{label}</span>
          <span className="text-xs text-on-surface-variant">{answer.word_count} words</span>
        </div>
        <span className="text-sm text-on-surface-variant">{position}</span>
      </div>

      <div className="mt-md rounded-lg border border-outline-variant p-md text-on-surface leading-relaxed whitespace-pre-wrap">
        <Highlighted text={answer.answer_text} words={answer.key_words_found} />
      </div>

      <div className="mt-sm flex flex-wrap items-center gap-xs text-xs">
        <span className={`pill ${verdict.cls}`}>{verdict.label}</span>
        {answer.key_words_missing.length > 0 && (
          <span className="text-on-surface-variant">
            Missing key words: <b className="text-on-surface">{answer.key_words_missing.join(', ')}</b>
          </span>
        )}
      </div>

      <div className="mt-md border-t border-outline-variant pt-md space-y-sm">
        <div className="flex flex-wrap items-end gap-sm">
          {steps ? (
            <div className="flex flex-wrap gap-xs" role="radiogroup" aria-label="Marks">
              {steps.map(v => {
                const on = draft.marks !== '' && Number(draft.marks) === v
                return (
                  <button key={v} role="radio" aria-checked={on} onClick={() => setDraft(d => ({ ...d, marks: v }))}
                    className={`min-w-11 h-11 px-sm rounded-lg border-2 font-bold ${on ? 'bg-primary text-on-primary border-primary' : 'border-outline-variant hover:bg-surface-container-low'}`}>
                    {fmt(v)}
                  </button>
                )
              })}
            </div>
          ) : (
            <label className="text-xs font-bold text-on-surface-variant">
              Marks (out of {fmt(question.max_marks)})
              <input type="number" min="0" max={question.max_marks} step="0.5" value={draft.marks}
                onChange={e => setDraft(d => ({ ...d, marks: e.target.value }))} className="input h-11 w-28 block mt-xs" />
            </label>
          )}
          <button onClick={() => setDraft(d => ({ ...d, marks: answer.suggested_marks }))}
            className="h-11 px-md rounded-lg border border-dashed border-outline text-sm hover:bg-surface-container-low">
            Use suggestion: {fmt(answer.suggested_marks)}
          </button>
        </div>

        <label className="block text-xs font-bold text-on-surface-variant">
          Comment for the student (optional)
          <textarea value={draft.comment} onChange={e => setDraft(d => ({ ...d, comment: e.target.value }))}
            maxLength={2000} rows={2} className="input mt-xs block w-full min-h-14"
            placeholder="e.g. Good start — also explain why the reaction needs sunlight." />
        </label>

        {error && <p role="alert" className="text-error text-sm font-bold">{error}</p>}

        <div className="flex flex-wrap items-center justify-between gap-sm">
          <div className="flex gap-xs">
            <button onClick={onPrev} disabled={!canPrev} className="btn-secondary px-md py-sm disabled:opacity-40">Previous</button>
            <button onClick={onNext} className="btn-secondary px-md py-sm">Skip</button>
            {marked && (
              <button onClick={onClear} disabled={saving} className="px-md py-sm text-sm text-on-surface-variant underline">
                Remove my mark
              </button>
            )}
          </div>
          <button onClick={onSave} disabled={saving} className="btn-primary px-lg py-sm disabled:opacity-50">
            {saving ? 'Saving...' : 'Save and next'}
          </button>
        </div>

        <p className="text-xs text-on-surface-variant">
          Keys: <kbd>0</kbd>–<kbd>9</kbd> set the mark, <kbd>H</kbd> adds a half, <kbd>S</kbd> uses the suggestion,
          {' '}<kbd>Enter</kbd> saves and moves on, <kbd>←</kbd> <kbd>→</kbd> move between answers.
        </p>
      </div>
    </section>
  )
}
