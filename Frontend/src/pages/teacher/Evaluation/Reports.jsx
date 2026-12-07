import { useEffect, useState } from 'react'
import TeacherShell, { Icon, StatCard } from '../../../components/TeacherShell.jsx'
import { teacherService } from '../../../services/teacherService.js'

// Teaching reports across the teacher's exams: class progress, the topics
// and questions students struggle with, and the students who need help.

const MARK = 'var(--color-primary-container)'
const GRID = 'var(--color-outline-variant)'
const INK_SOFT = 'var(--color-on-surface-variant)'

const pct = (n) => (n == null ? '—' : `${Math.round(n * 10) / 10}%`)
const shortDate = (d) => new Date(d).toLocaleDateString([], { day: 'numeric', month: 'short' })

const LEVEL = {
  weak: { label: 'Weak', icon: 'trending_down', cls: 'bg-error-container text-error' },
  average: { label: 'Getting there', icon: 'trending_flat', cls: 'bg-secondary-fixed text-on-surface' },
  strong: { label: 'Strong', icon: 'trending_up', cls: 'bg-tertiary-fixed text-on-tertiary-container' },
  unknown: { label: 'No data', icon: 'remove', cls: 'bg-surface-container-high text-on-surface-variant' },
}

function LevelChip({ level }) {
  const l = LEVEL[level] || LEVEL.unknown
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-bold px-2 py-0.5 rounded-full ${l.cls}`}>
      <Icon className="text-sm">{l.icon}</Icon>{l.label}
    </span>
  )
}

// ── Class progress: one column per exam, its average score ──

function ProgressChart({ points }) {
  const [hover, setHover] = useState(null)
  const band = 72
  const W = Math.max(360, points.length * band + 48)
  const H = 220
  const top = 16
  const bottom = 44
  const left = 40
  const plotH = H - top - bottom
  const y = (v) => top + plotH * (1 - v / 100)
  const barW = 24
  const last = points.length - 1

  return (
    <div className="relative">
      <div className="overflow-x-auto">
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="list"
          aria-label={`Class average for ${points.length} exam${points.length === 1 ? '' : 's'}, oldest first`}
          onPointerLeave={() => setHover(null)}>
          {[0, 50, 100].map(t => (
            <g key={t}>
              <line x1={left} x2={W - 8} y1={y(t)} y2={y(t)} stroke={GRID} strokeWidth="1" />
              <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill={INK_SOFT} style={{ fontVariantNumeric: 'tabular-nums' }}>{t}%</text>
            </g>
          ))}
          {points.map((p, i) => {
            const cx = left + band / 2 + i * band
            const v = p.average ?? 0
            const h = Math.max(0, y(0) - y(v))
            const x0 = cx - barW / 2
            const r = Math.min(4, h)
            // 4px rounded top, square at the baseline.
            const d = h > 0
              ? `M${x0},${y(0)} V${y(v) + r} Q${x0},${y(v)} ${x0 + r},${y(v)} H${x0 + barW - r} Q${x0 + barW},${y(v)} ${x0 + barW},${y(v) + r} V${y(0)} Z`
              : ''
            const label = p.title.length > 11 ? `${p.title.slice(0, 10)}…` : p.title
            const on = hover === i
            return (
              <g key={p.exam_id} tabIndex={0} role="listitem"
                aria-label={`${p.title}, ${shortDate(p.start_time)}: class average ${pct(p.average)}, ${pct(p.pass_rate)} passed`}
                onPointerEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}
                className="outline-none">
                <rect x={cx - band / 2} y={top} width={band} height={plotH + 28} fill="transparent" />
                {d && <path d={d} fill={MARK} opacity={hover == null || on ? 1 : 0.55} />}
                <line x1={cx - band / 2 + 10} x2={cx + band / 2 - 10} y1={y(p.pass_percentage)} y2={y(p.pass_percentage)}
                  stroke={INK_SOFT} strokeWidth="2" strokeLinecap="round" />
                {i === last && p.average != null && (
                  <text x={cx} y={y(v) - 6} textAnchor="middle" fontSize="12" fontWeight="700" fill="var(--color-on-surface)">{pct(p.average)}</text>
                )}
                <text x={cx} y={H - bottom + 18} textAnchor="middle" fontSize="11" fill="var(--color-on-surface)">{label}</text>
                <text x={cx} y={H - bottom + 32} textAnchor="middle" fontSize="10" fill={INK_SOFT}>{shortDate(p.start_time)}</text>
                {on && <rect x={cx - band / 2 + 2} y={top} width={band - 4} height={plotH} fill="none" stroke={GRID} strokeWidth="1" rx="4" />}
              </g>
            )
          })}
        </svg>
      </div>
      {hover != null && points[hover] && (
        <div className="absolute z-10 pointer-events-none bg-surface-container-lowest border border-outline-variant rounded-lg shadow-lg px-sm py-xs text-xs"
          style={{ left: Math.min(48 + hover * band, W - 180), top: 0 }} role="status">
          <p className="text-base font-bold text-on-surface">{pct(points[hover].average)}</p>
          <p className="text-on-surface-variant">{points[hover].title} • {shortDate(points[hover].start_time)}</p>
          <p className="text-on-surface-variant">{points[hover].papers} paper{points[hover].papers === 1 ? '' : 's'} • {pct(points[hover].pass_rate)} passed</p>
        </div>
      )}
      <div className="flex flex-wrap gap-md text-xs text-on-surface-variant mt-xs" aria-hidden="true">
        <span className="inline-flex items-center gap-1"><span className="inline-block w-3 h-3 rounded-sm" style={{ background: MARK }} />Class average</span>
        <span className="inline-flex items-center gap-1"><span className="inline-block w-4 h-0.5 rounded" style={{ background: INK_SOFT }} />Pass mark</span>
      </div>
    </div>
  )
}

// ── One student's scores next to the class average ──

function StudentProgress({ detail }) {
  if (!detail) return <p className="text-sm text-on-surface-variant" role="status">Loading...</p>
  if (detail.error) return <p className="text-sm text-error">{detail.error}</p>
  return (
    <div className="grid md:grid-cols-2 gap-lg">
      <div>
        <p className="text-sm font-bold text-on-surface mb-xs">Exam by exam</p>
        <ul className="space-y-sm">
          {detail.history.map(h => (
            <li key={h.exam_id}>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-on-surface">{h.title} <span className="text-on-surface-variant">• {shortDate(h.start_time)}</span></span>
                <span className="font-bold text-on-surface">{pct(h.score)} <span className="font-normal text-on-surface-variant">(class {pct(h.class_average)})</span></span>
              </div>
              <div className="relative h-2.5 rounded-full bg-surface-container-high" aria-hidden="true">
                <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, h.score ?? 0))}%`, background: MARK }} />
                {h.class_average != null && (
                  <span className="absolute -top-1 h-[18px] w-0.5 rounded" style={{ left: `calc(${h.class_average}% - 1px)`, background: INK_SOFT }} />
                )}
              </div>
            </li>
          ))}
        </ul>
        <div className="flex gap-md text-xs text-on-surface-variant mt-sm" aria-hidden="true">
          <span className="inline-flex items-center gap-1"><span className="inline-block w-3 h-3 rounded-sm" style={{ background: MARK }} />Their score</span>
          <span className="inline-flex items-center gap-1"><span className="inline-block w-0.5 h-3 rounded" style={{ background: INK_SOFT }} />Class average</span>
        </div>
      </div>
      <div>
        <p className="text-sm font-bold text-on-surface mb-xs">Topics</p>
        <ul className="divide-y divide-outline-variant/50">
          {detail.topics.map(t => (
            <li key={t.topic} className="flex items-center justify-between gap-sm py-1.5 text-sm">
              <span className="text-on-surface">{t.topic}</span>
              <span className="flex items-center gap-sm"><span className="font-bold">{pct(t.average)}</span><LevelChip level={t.level} /></span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

export default function Reports({ page, setPage }) {
  const [subject, setSubject] = useState('')
  const [examId, setExamId] = useState('')
  const [report, setReport] = useState({ key: null, data: null, error: '' })
  const [allQuestions, setAllQuestions] = useState(false)
  const [openStudent, setOpenStudent] = useState(null)
  const [details, setDetails] = useState({})
  const [onlyNeedsHelp, setOnlyNeedsHelp] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState('')

  const key = `${subject}|${examId}`
  useEffect(() => {
    let cancelled = false
    const params = {}
    if (subject) params.subject = subject
    if (examId) params.exam_id = examId
    teacherService.getReportOverview(params)
      .then(data => { if (!cancelled) setReport({ key, data, error: '' }) })
      .catch(err => { if (!cancelled) setReport({ key, data: null, error: err.message || 'The report could not be loaded.' }) })
    return () => { cancelled = true }
  }, [key, subject, examId])

  const ready = report.key === key
  const rep = ready ? report.data : null

  function chooseSubject(value) {
    setSubject(value)
    setExamId('')
    setOpenStudent(null)
    setDetails({})
  }

  function chooseExam(value) {
    setExamId(value)
    setOpenStudent(null)
  }

  function toggleStudent(id) {
    if (openStudent === id) { setOpenStudent(null); return }
    setOpenStudent(id)
    const dkey = `${subject}|${id}`
    if (details[dkey]) return
    teacherService.getStudentReport(id, subject ? { subject } : {})
      .then(d => setDetails(p => ({ ...p, [dkey]: d })))
      .catch(err => setDetails(p => ({ ...p, [dkey]: { error: err.message || 'Could not load this student.' } })))
  }

  async function download() {
    setDownloading(true)
    setDownloadError('')
    try {
      const params = {}
      if (subject) params.subject = subject
      if (examId) params.exam_id = examId
      await teacherService.downloadReport(params)
    } catch (err) {
      setDownloadError(err.message || 'The Excel file could not be made.')
    } finally {
      setDownloading(false)
    }
  }

  const questions = rep ? (allQuestions ? rep.questions : rep.questions.slice(0, 8)) : []
  const students = rep ? rep.students.filter(s => !onlyNeedsHelp || s.needs_help) : []
  const hasData = rep && rep.summary.papers > 0

  return (
    <TeacherShell page={page} setPage={setPage} title="Reports">
      <div className="flex flex-wrap justify-between items-end gap-md mb-lg">
        <div>
          <h1 className="text-4xl font-extrabold text-primary">Reports</h1>
          <p className="text-on-surface-variant">How your classes are doing over time, what they find hard, and who needs help.</p>
        </div>
        <div className="flex flex-wrap items-end gap-sm">
          <label className="flex flex-col gap-1 text-xs font-bold text-on-surface-variant">
            Subject
            <select className="input h-10 min-w-[10rem]" value={subject} onChange={e => chooseSubject(e.target.value)}>
              <option value="">All subjects</option>
              {(rep?.subjects || report.data?.subjects || []).map(s => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs font-bold text-on-surface-variant">
            Exam
            <select className="input h-10 min-w-[14rem]" value={examId} onChange={e => chooseExam(e.target.value)}>
              <option value="">All exams</option>
              {(rep?.exam_options || []).map(o => (
                <option key={o.exam_id} value={o.exam_id}>{o.title} ({o.papers} paper{o.papers === 1 ? '' : 's'})</option>
              ))}
            </select>
          </label>
          <button type="button" onClick={download} disabled={downloading || !hasData} className="btn-secondary h-10 px-md inline-flex items-center gap-xs">
            <Icon className="text-base">download</Icon>{downloading ? 'Preparing...' : 'Download Excel'}
          </button>
        </div>
      </div>

      {downloadError && <div className="mb-md rounded-lg bg-error-container p-sm text-label-md text-error font-bold" role="alert">{downloadError}</div>}

      {!ready ? (
        <p className="text-on-surface-variant" role="status">Loading the report...</p>
      ) : report.error ? (
        <div className="rounded-lg bg-error-container p-sm text-label-md text-error font-bold" role="alert">{report.error}</div>
      ) : !hasData ? (
        <div className="card p-xl text-center space-y-sm">
          <Icon className="text-5xl text-outline-variant">analytics</Icon>
          <p className="text-lg font-bold text-primary">Nothing to report yet</p>
          <p className="text-on-surface-variant">Reports fill in once students submit {examId ? 'this exam' : subject ? `a ${subject} exam` : 'one of your exams'}.</p>
        </div>
      ) : (
        <div className="space-y-lg">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-gutter">
            <StatCard label="Average score" value={pct(rep.summary.average)}
              hint={`${rep.summary.papers} paper${rep.summary.papers === 1 ? '' : 's'} from ${rep.summary.students} student${rep.summary.students === 1 ? '' : 's'}`} />
            <StatCard label="Pass rate" value={pct(rep.summary.pass_rate)} hint={`Across ${rep.summary.exams} exam${rep.summary.exams === 1 ? '' : 's'}`} />
            <StatCard label="Students needing help" value={String(rep.summary.needs_help)} hint="Low average, failed, or a big drop" />
            <StatCard label="Integrity" value={pct(rep.summary.integrity)} hint="Average from proctoring" />
          </div>

          <section className="card p-md" aria-labelledby="progress-title">
            <h2 id="progress-title" className="text-xl font-bold text-primary">Class progress</h2>
            <p className="text-sm text-on-surface-variant mb-md">The class average in each exam, oldest first. Hover or tab to a column for details.</p>
            <ProgressChart points={rep.trend} />
            <details className="mt-sm">
              <summary className="text-sm font-bold text-secondary cursor-pointer">Show as a table</summary>
              <table className="w-full text-left text-sm mt-sm">
                <thead><tr className="bg-surface-container-low">
                  <th className="table-th">Exam</th><th className="table-th">Date</th><th className="table-th">Papers</th>
                  <th className="table-th">Average</th><th className="table-th">Passed</th><th className="table-th">Pass mark</th>
                </tr></thead>
                <tbody>
                  {rep.trend.map(t => (
                    <tr key={t.exam_id} className="border-t border-outline-variant/50">
                      <td className="table-td">{t.title}</td><td className="table-td">{shortDate(t.start_time)}</td>
                      <td className="table-td">{t.papers}</td><td className="table-td">{pct(t.average)}</td>
                      <td className="table-td">{pct(t.pass_rate)}</td><td className="table-td">{pct(t.pass_percentage)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </section>

          <div className="grid lg:grid-cols-2 gap-lg">
            <section className="card p-md" aria-labelledby="topics-title">
              <h2 id="topics-title" className="text-xl font-bold text-primary">Topics</h2>
              <p className="text-sm text-on-surface-variant mb-md">Share of the marks the class earned in each topic, weakest first.</p>
              <ul className="space-y-sm">
                {rep.topics.map(t => (
                  <li key={t.topic} title={`${t.answers} answers from ${t.students} student${t.students === 1 ? '' : 's'} on ${t.questions} question${t.questions === 1 ? '' : 's'}`}>
                    <div className="flex items-center justify-between gap-sm mb-1">
                      <span className="text-sm text-on-surface">{t.topic}{t.subject && !subject ? <span className="text-on-surface-variant"> • {t.subject}</span> : null}</span>
                      <LevelChip level={t.level} />
                    </div>
                    <div className="flex items-center gap-sm">
                      <div className="flex-1 h-2.5 rounded-full bg-surface-container-high" aria-hidden="true">
                        <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, t.average ?? 0))}%`, background: MARK }} />
                      </div>
                      <span className="text-sm font-bold text-on-surface w-14 text-right" style={{ fontVariantNumeric: 'tabular-nums' }}>{pct(t.average)}</span>
                    </div>
                  </li>
                ))}
              </ul>
            </section>

            <section className="card p-md" aria-labelledby="questions-title">
              <h2 id="questions-title" className="text-xl font-bold text-primary">Questions students found hardest</h2>
              <p className="text-sm text-on-surface-variant mb-md">Lowest share of marks earned first. Worth going over in class.</p>
              <ol className="space-y-md">
                {questions.map(q => (
                  <li key={q.question_id}>
                    <p className="text-sm font-bold text-on-surface line-clamp-2">{q.text}</p>
                    <p className="text-xs text-on-surface-variant">{q.topic} • {q.question_type.replace('_', ' ')} • {q.exams.join(', ')}</p>
                    <div className="flex items-center gap-sm mt-1">
                      <div className="flex-1 h-2 rounded-full bg-surface-container-high" aria-hidden="true">
                        <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, q.success ?? 0))}%`, background: MARK }} />
                      </div>
                      <span className="text-xs text-on-surface w-40 text-right">
                        <b>{pct(q.success)}</b> of marks earned
                      </span>
                    </div>
                    <p className="text-xs text-on-surface-variant mt-0.5">
                      {q.attempts} paper{q.attempts === 1 ? '' : 's'}
                      {q.blank > 0 && ` • ${pct(q.blank)} left it blank`}
                      {q.to_mark > 0 && ` • ${q.to_mark} still to mark`}
                    </p>
                  </li>
                ))}
              </ol>
              {rep.questions.length > 8 && (
                <button type="button" onClick={() => setAllQuestions(v => !v)} className="mt-md text-sm font-bold text-secondary hover:underline">
                  {allQuestions ? 'Show the hardest 8' : `Show all ${rep.questions.length} questions`}
                </button>
              )}
            </section>
          </div>

          <section className="card overflow-hidden" aria-labelledby="students-title">
            <div className="flex flex-wrap items-center justify-between gap-md p-md border-b border-outline-variant">
              <div>
                <h2 id="students-title" className="text-xl font-bold text-primary">Students</h2>
                <p className="text-sm text-on-surface-variant">Those who need help are listed first. Open a student to see their progress.</p>
              </div>
              <label className="inline-flex items-center gap-xs text-sm text-on-surface cursor-pointer">
                <input type="checkbox" checked={onlyNeedsHelp} onChange={e => setOnlyNeedsHelp(e.target.checked)} className="rounded" />
                Only students needing help ({rep.summary.needs_help})
              </label>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="bg-surface-container-low">
                    <th className="table-th">Student</th>
                    <th className="table-th">Exams</th>
                    <th className="table-th">Average</th>
                    <th className="table-th">Latest</th>
                    <th className="table-th">Change</th>
                    <th className="table-th">Weakest topic</th>
                    <th className="table-th">Integrity</th>
                    <th className="table-th"><span className="sr-only">Progress</span></th>
                  </tr>
                </thead>
                <tbody>
                  {students.length === 0 && (
                    <tr><td colSpan={8} className="table-td text-center text-on-surface-variant py-xl">Nobody needs extra help right now.</td></tr>
                  )}
                  {students.map(s => {
                    const open = openStudent === s.student_id
                    return [
                      <tr key={s.student_id} className="border-t border-outline-variant/50 align-top">
                        <td className="table-td">
                          <p className="font-bold text-on-surface">{s.name}</p>
                          <p className="text-xs text-on-surface-variant">{[s.roll_number, s.email].filter(Boolean).join(' • ')}</p>
                          {s.needs_help && (
                            <p className="mt-1 inline-flex items-start gap-1 text-xs font-bold text-error">
                              <Icon className="text-sm">flag</Icon>{s.reasons.join(' • ')}
                            </p>
                          )}
                        </td>
                        <td className="table-td">{s.exams_taken} <span className="text-xs text-on-surface-variant">({s.passed} passed)</span></td>
                        <td className="table-td font-bold">{pct(s.average)}</td>
                        <td className="table-td">{pct(s.latest)}</td>
                        <td className="table-td">
                          {s.change == null ? <span className="text-on-surface-variant">—</span> : (
                            <span className="inline-flex items-center gap-0.5">
                              <Icon className="text-sm">{s.change > 0 ? 'arrow_upward' : s.change < 0 ? 'arrow_downward' : 'remove'}</Icon>
                              {s.change > 0 ? '+' : ''}{Math.round(s.change * 10) / 10} pts
                            </span>
                          )}
                        </td>
                        <td className="table-td">{s.weakest_topic || <span className="text-on-surface-variant">—</span>}</td>
                        <td className="table-td">{pct(s.integrity)}</td>
                        <td className="table-td text-right">
                          <button type="button" onClick={() => toggleStudent(s.student_id)} aria-expanded={open}
                            className="text-secondary font-bold hover:underline whitespace-nowrap">
                            {open ? 'Hide progress' : 'View progress'}
                          </button>
                        </td>
                      </tr>,
                      open && (
                        <tr key={`${s.student_id}-detail`} className="bg-surface-container-low">
                          <td colSpan={8} className="table-td">
                            <StudentProgress detail={details[`${subject}|${s.student_id}`]} />
                          </td>
                        </tr>
                      ),
                    ]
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
