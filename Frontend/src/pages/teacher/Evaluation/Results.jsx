import { useCallback, useEffect, useState } from 'react'
import TeacherShell, { Icon, StatCard } from '../../../components/TeacherShell.jsx'
import { teacherService } from '../../../services/teacherService.js'

// Class results: how an exam went, when students see their result, and the
// marks as an Excel file.

const RELEASE = [
  { mode: 'immediate', label: 'Right after they submit', hint: 'Each student sees their result as soon as they finish.' },
  { mode: 'hidden', label: 'Hidden until I publish', hint: 'Nobody sees a result yet. Mark first, then publish.' },
  { mode: 'published', label: 'Published', hint: 'Everyone who submitted can see their result.' },
]

const REVIEW = [
  { mode: 'none', label: 'Score only', hint: 'Students see their score and your comments, not the questions.' },
  { mode: 'answers', label: 'Their answers and marks', hint: 'Each question with what they answered and the marks they got.' },
  { mode: 'full', label: 'Answers, marks and correct answers', hint: 'Also the correct answer and explanation for every question.' },
]

const FILTERS = [
  ['all', 'All students'],
  ['passed', 'Passed'],
  ['failed', 'Failed'],
  ['to_mark', 'Has answers to mark'],
  ['missing', 'Not submitted'],
]

const STATUS = {
  submitted: 'Submitted',
  in_progress: 'Started, not submitted',
  not_started: 'Not started',
}

const pct = (n) => (n == null ? '—' : `${Number.isInteger(n) ? n : n.toFixed(1)}%`)
const num = (n) => (n == null ? '—' : Number.isInteger(n) ? String(n) : n.toFixed(1))
const when = (d) => (d ? new Date(d).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—')

// The portal opens this page as /teacher/results?id=<examId>.
function examIdFromUrl() {
  const id = Number(new URLSearchParams(window.location.search).get('id'))
  return Number.isInteger(id) && id > 0 ? id : null
}

export default function Results({ page, setPage }) {
  const [exams, setExams] = useState(null)
  const [chosenExamId, setChosenExamId] = useState(examIdFromUrl)
  const [detail, setDetail] = useState(null)
  const [filter, setFilter] = useState('all')
  const [confirmPublish, setConfirmPublish] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')

  useEffect(() => {
    teacherService.getResultsExams()
      .then(setExams)
      .catch(err => { setLoadError(err.message || 'Could not load your exams.'); setExams([]) })
  }, [])

  const examId = chosenExamId ?? exams?.[0]?.exam_id ?? null

  const loadDetail = useCallback((id) => teacherService.getExamResults(id)
    .then(setDetail)
    .catch(err => setLoadError(err.message || 'Could not load the results.')), [])
  useEffect(() => { if (examId) loadDetail(examId) }, [examId, loadDetail])

  const ready = !!detail && detail.exam_id === examId

  function chooseExam(id) {
    setChosenExamId(id)
    setFilter('all')
    setConfirmPublish(false)
    setError('')
    setLoadError('')
  }

  async function setRelease(mode) {
    if (!ready || mode === detail.release) return
    if (mode === 'published' && detail.summary.to_mark > 0 && !confirmPublish) {
      setConfirmPublish(true)
      return
    }
    setConfirmPublish(false)
    setError('')
    setBusy('release')
    try {
      const res = await teacherService.setResultsRelease(examId, mode)
      setDetail(d => ({ ...d, release: res.release, published_at: res.published_at }))
      setExams(list => list.map(e => e.exam_id === examId ? { ...e, release: res.release, published_at: res.published_at } : e))
    } catch (err) {
      setError(err.message || 'Could not change who sees the results.')
    } finally {
      setBusy('')
    }
  }

  async function setReview(mode) {
    if (!ready || mode === (detail.answer_review || 'none')) return
    setError('')
    setBusy('review')
    try {
      const res = await teacherService.setAnswerReview(examId, mode)
      setDetail(d => ({ ...d, answer_review: res.answer_review }))
    } catch (err) {
      setError(err.message || 'Could not change what students can review.')
    } finally {
      setBusy('')
    }
  }

  async function download() {
    setError('')
    setBusy('download')
    try {
      await teacherService.downloadResults(examId)
    } catch (err) {
      setError(err.message || 'The Excel file could not be made.')
    } finally {
      setBusy('')
    }
  }

  const students = ready ? detail.students.filter(s => {
    if (filter === 'passed') return s.passed === true
    if (filter === 'failed') return s.passed === false
    if (filter === 'to_mark') return s.to_mark > 0
    if (filter === 'missing') return s.status !== 'submitted'
    return true
  }) : []

  return (
    <TeacherShell page={page} setPage={setPage} title="Results">
      <div className="flex flex-wrap justify-between items-end gap-md mb-lg">
        <div>
          <h1 className="text-4xl font-extrabold text-primary">Results</h1>
          <p className="text-on-surface-variant">See how the class did, choose when students see their results, and download the marks.</p>
        </div>
        {exams?.length > 0 && (
          <label className="flex flex-col gap-1 text-xs font-bold text-on-surface-variant">
            Exam
            <select value={examId ?? ''} onChange={e => chooseExam(Number(e.target.value))} className="input h-10 min-w-[16rem]">
              {exams.map(e => (
                <option key={e.exam_id} value={e.exam_id}>
                  {e.title} — {e.submitted} of {e.assigned} submitted
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {loadError && <div className="mb-md rounded-lg bg-error-container p-sm text-label-md text-error font-bold" role="alert">{loadError}</div>}

      {exams === null ? (
        <p className="text-on-surface-variant" role="status">Loading...</p>
      ) : exams.length === 0 ? (
        <div className="card p-xl text-center space-y-sm">
          <Icon className="text-5xl text-outline-variant">leaderboard</Icon>
          <p className="text-lg font-bold text-primary">No results yet</p>
          <p className="text-on-surface-variant">Results show up here once you publish an exam and students take it.</p>
          <button type="button" onClick={() => setPage('scheduling')} className="btn-primary px-lg py-sm mt-sm">Go to the exam schedule</button>
        </div>
      ) : !ready ? (
        <p className="text-on-surface-variant" role="status">Loading results...</p>
      ) : (
        <div className="space-y-lg">
          <section className="card p-md flex flex-wrap items-center justify-between gap-md">
            <div>
              <h2 className="text-xl font-bold text-primary">{detail.title}</h2>
              <p className="text-sm text-on-surface-variant">
                {detail.subject} • {new Date(detail.start_time).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })} • {detail.total_marks} marks • pass mark {detail.pass_mark} ({pct(detail.pass_percentage)})
              </p>
            </div>
            <button type="button" onClick={download} disabled={busy === 'download'} className="btn-secondary px-md py-sm inline-flex items-center gap-xs">
              <Icon className="text-base">download</Icon>{busy === 'download' ? 'Preparing...' : 'Download Excel'}
            </button>
          </section>

          {error && <div className="rounded-lg bg-error-container p-sm text-label-md text-error font-bold" role="alert">{error}</div>}

          {detail.summary.to_mark > 0 && (
            <div className="rounded-lg border border-secondary/30 bg-secondary-fixed/30 p-md flex flex-wrap items-center justify-between gap-md" role="note">
              <p className="text-sm text-on-surface flex items-start gap-sm">
                <Icon className="text-secondary shrink-0">rate_review</Icon>
                <span>
                  {detail.summary.to_mark === 1 ? '1 written answer' : `${detail.summary.to_mark} written answers`} from{' '}
                  {detail.summary.students_to_mark === 1 ? '1 student' : `${detail.summary.students_to_mark} students`} still need marking.
                  Their scores use the automatic check until you mark them.
                </span>
              </p>
              <button type="button" onClick={() => setPage('answerEvaluation', examId)} className="btn-primary px-md py-sm">Mark them</button>
            </div>
          )}

          <section className="card p-md" aria-labelledby="release-title">
            <h3 id="release-title" className="text-base font-bold text-on-surface mb-sm">When students see their result</h3>
            <div role="radiogroup" aria-labelledby="release-title" className="grid md:grid-cols-3 gap-sm">
              {RELEASE.map(r => {
                const on = detail.release === r.mode
                return (
                  <button key={r.mode} type="button" role="radio" aria-checked={on} disabled={busy === 'release'}
                    onClick={() => setRelease(r.mode)}
                    className={`text-left p-md rounded-lg border transition-colors ${on ? 'border-secondary bg-secondary-fixed/30' : 'border-outline-variant hover:bg-surface-container-low'}`}>
                    <span className="flex items-center gap-xs text-sm font-bold text-on-surface">
                      <Icon className={`text-base ${on ? 'text-secondary' : 'text-outline'}`}>{on ? 'radio_button_checked' : 'radio_button_unchecked'}</Icon>
                      {r.label}
                    </span>
                    <span className="block text-xs text-on-surface-variant mt-xs">
                      {r.mode === 'published' && on && detail.published_at ? `Published ${when(detail.published_at)}.` : r.hint}
                    </span>
                  </button>
                )
              })}
            </div>
            {confirmPublish && (
              <div className="mt-sm rounded-lg border border-error/30 bg-error-container/20 p-md flex flex-wrap items-center justify-between gap-md" role="alert">
                <p className="text-sm text-on-surface">
                  {detail.summary.to_mark === 1 ? '1 written answer is' : `${detail.summary.to_mark} written answers are`} not marked yet.
                  Students will see the automatic mark for {detail.summary.to_mark === 1 ? 'it' : 'them'}, which may change once you mark.
                </p>
                <div className="flex gap-sm">
                  <button type="button" onClick={() => setConfirmPublish(false)} className="px-md py-sm text-sm font-bold text-on-surface-variant hover:bg-surface-container-high rounded-lg">Not yet</button>
                  <button type="button" onClick={() => setRelease('published')} className="btn-primary px-md py-sm">Publish anyway</button>
                </div>
              </div>
            )}
          </section>

          <section className="card p-md" aria-labelledby="review-title">
            <h3 id="review-title" className="text-base font-bold text-on-surface">What students can look back at</h3>
            <p className="text-xs text-on-surface-variant mb-sm">Shown to each student once their result is out. Change it any time.</p>
            <div role="radiogroup" aria-labelledby="review-title" className="grid md:grid-cols-3 gap-sm">
              {REVIEW.map(r => {
                const on = (detail.answer_review || 'none') === r.mode
                return (
                  <button key={r.mode} type="button" role="radio" aria-checked={on} disabled={busy === 'review'}
                    onClick={() => setReview(r.mode)}
                    className={`text-left p-md rounded-lg border transition-colors ${on ? 'border-secondary bg-secondary-fixed/30' : 'border-outline-variant hover:bg-surface-container-low'}`}>
                    <span className="flex items-center gap-xs text-sm font-bold text-on-surface">
                      <Icon className={`text-base ${on ? 'text-secondary' : 'text-outline'}`}>{on ? 'radio_button_checked' : 'radio_button_unchecked'}</Icon>
                      {r.label}
                    </span>
                    <span className="block text-xs text-on-surface-variant mt-xs">{r.hint}</span>
                  </button>
                )
              })}
            </div>
          </section>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-gutter">
            <StatCard label="Submitted" value={`${detail.summary.submitted} / ${detail.summary.assigned}`}
              hint={detail.summary.assigned - detail.summary.submitted > 0 ? `${detail.summary.assigned - detail.summary.submitted} not submitted` : 'Everyone submitted'} />
            <StatCard label="Average" value={pct(detail.summary.average)} hint="Of those who submitted" />
            <StatCard label="Highest / lowest" value={detail.summary.highest == null ? '—' : `${pct(detail.summary.highest)} / ${pct(detail.summary.lowest)}`} />
            <StatCard label="Passed" value={`${detail.summary.passed} / ${detail.summary.passed + detail.summary.failed}`}
              hint={detail.summary.failed ? `${detail.summary.failed} below the pass mark` : 'Nobody below the pass mark'} />
          </div>

          <section className="card overflow-hidden" aria-labelledby="students-title">
            <div className="flex flex-wrap items-center justify-between gap-md p-md border-b border-outline-variant">
              <h3 id="students-title" className="text-base font-bold text-on-surface">Students ({students.length})</h3>
              <div className="flex flex-wrap gap-xs" role="group" aria-label="Show">
                {FILTERS.map(([k, label]) => (
                  <button key={k} type="button" aria-pressed={filter === k} onClick={() => setFilter(k)}
                    className={`px-sm py-1 rounded-full text-xs font-bold border ${filter === k ? 'bg-primary text-on-primary border-primary' : 'border-outline-variant text-on-surface-variant hover:bg-surface-container-low'}`}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="bg-surface-container-low">
                    <th className="table-th">Rank</th>
                    <th className="table-th">Student</th>
                    <th className="table-th">Marks</th>
                    <th className="table-th">Score</th>
                    <th className="table-th">Result</th>
                    <th className="table-th">To mark</th>
                    <th className="table-th">Integrity</th>
                    <th className="table-th">Submitted</th>
                  </tr>
                </thead>
                <tbody>
                  {students.length === 0 ? (
                    <tr><td colSpan={8} className="table-td text-center text-on-surface-variant py-xl">
                      {detail.students.length === 0 ? 'No students are assigned to this exam yet.' : 'No students match this filter.'}
                    </td></tr>
                  ) : students.map(s => {
                    const done = s.status === 'submitted'
                    return (
                      <tr key={s.student_id} className="border-t border-outline-variant/50">
                        <td className="table-td font-bold text-primary">{s.rank ?? '—'}</td>
                        <td className="table-td">
                          <p className="font-bold text-on-surface">{s.name}</p>
                          <p className="text-xs text-on-surface-variant">{[s.roll_number, s.email].filter(Boolean).join(' • ')}</p>
                        </td>
                        {done ? (
                          <>
                            <td className="table-td">{num(s.earned_marks)} / {num(s.total_marks)}</td>
                            <td className="table-td font-bold">{pct(s.percentage)}</td>
                            <td className="table-td">
                              <span className={`text-xs font-bold px-2 py-0.5 rounded-full ${s.passed ? 'bg-tertiary-fixed text-on-tertiary-container' : 'bg-error-container text-error'}`}>
                                {s.passed ? 'Pass' : 'Fail'}
                              </span>
                            </td>
                            <td className="table-td">
                              {s.to_mark > 0 ? (
                                <button type="button" onClick={() => setPage('answerEvaluation', examId)} className="text-secondary font-bold hover:underline">{s.to_mark}</button>
                              ) : <span className="text-on-surface-variant">—</span>}
                            </td>
                            <td className="table-td">{pct(s.integrity)}</td>
                            <td className="table-td text-on-surface-variant">{when(s.submitted_at)}</td>
                          </>
                        ) : (
                          <td colSpan={6} className="table-td text-on-surface-variant">{STATUS[s.status]}</td>
                        )}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </TeacherShell>
  )
}
