import { useCallback, useEffect, useRef, useState } from 'react'
import TeacherShell, { Icon, StatCard } from '../../../components/TeacherShell.jsx'
import { teacherProctorService as live } from '../../../services/teacherProctorService.js'
import useLiveFeeds from '../../../hooks/useLiveFeeds.js'
import LiveCameras from './LiveCameras.jsx'
import StudentQuestions from './StudentQuestions.jsx'
import { eventName } from '../../../utils/eventNames.js'

const REFRESH_MS = 5000
// The room as loaded, and when (to count time left down between loads).
const stamped = (key, data) => ({ key, data, at: Date.now() })
const EXTRA_CHOICES = [5, 10, 15, 30]

// The server sends UTC without a zone; read it as UTC.
const toDate = (d) => (d ? new Date(/[zZ]|[+-]\d\d:\d\d$/.test(d) ? d : `${d}Z`) : null)
const clock = (d) => (d ? toDate(d).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '')

function duration(sec) {
  if (sec == null) return ''
  const s = Math.max(0, sec)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const r = s % 60
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}`
}

function ago(d, now) {
  if (!d) return ''
  const s = Math.max(0, Math.round((now - toDate(d).getTime()) / 1000))
  if (s < 60) return 'just now'
  const m = Math.round(s / 60)
  return m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`
}

const STATES = {
  writing: { label: 'Writing', icon: 'edit_note', tone: 'text-primary' },
  not_started: { label: 'Not started', icon: 'schedule', tone: 'text-on-surface-variant' },
  submitted: { label: 'Submitted', icon: 'task_alt', tone: 'text-tertiary' },
  absent: { label: 'Absent', icon: 'person_off', tone: 'text-on-surface-variant' },
}

function examLabel(e) {
  if (e.status === 'active') return `${e.title} (running)`
  if (e.status === 'scheduled') return `${e.title} (starts ${toDate(e.start_time).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })})`
  return `${e.title} (ended)`
}

export default function LiveExamControlRoom({ page, setPage }) {
  const [exams, setExams] = useState(null)
  const [examId, setExamId] = useState(null)
  const [room, setRoom] = useState({ key: null, data: null, at: 0 })
  const [alerts, setAlerts] = useState({ key: null, list: [] })
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [now, setNow] = useState(() => Date.now())
  const [busy, setBusy] = useState(false)
  const [allExtra, setAllExtra] = useState(10)
  const [confirmEnd, setConfirmEnd] = useState(false)
  const [message, setMessage] = useState('')
  const [messageTo, setMessageTo] = useState('')
  const [timeFor, setTimeFor] = useState(null) // student_id whose "+ time" choices are open
  const [snapshot, setSnapshot] = useState(null) // an alert's webcam frame, shown large
  // Bumped by every action, so a refresh that started before it can't put back older data.
  const version = useRef(0)

  useEffect(() => {
    live.getLiveExams()
      .then(list => {
        const items = Array.isArray(list) ? list : []
        setExams(items)
        setExamId(prev => prev ?? items[0]?.id ?? null)
      })
      .catch(err => { setExams([]); setError(err?.message || 'The exams could not be loaded.') })
  }, [])

  const load = useCallback(() => {
    if (!examId) return
    const v = version.current
    live.getLiveRoom(examId)
      .then(data => { if (v === version.current) { setRoom(stamped(examId, data)); setError('') } })
      .catch(err => setError(err?.message || 'The live room could not be loaded.'))
    live.getExamProctorEvents(examId)
      .then(list => setAlerts({ key: examId, list: (Array.isArray(list) ? list : []).filter(e => e.event_type === 'teacher_snapshot' || (e.severity !== 'low' && e.event_type !== 'student_verified')) }))
      .catch(() => setAlerts({ key: examId, list: [] }))
  }, [examId])

  useEffect(() => {
    if (!examId) return
    const first = setTimeout(load, 0)
    const id = setInterval(load, REFRESH_MS)
    return () => { clearTimeout(first); clearInterval(id) }
  }, [examId, load])

  // Count the time left down between refreshes.
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [])

  const data = room.key === examId ? room.data : null
  const exam = data?.exam
  const students = data?.students || []
  const running = exam?.status === 'active' && !exam?.ended_at
  const elapsed = Math.floor((now - room.at) / 1000)
  const flagged = students.filter(s => s.open_alerts > 0).length
  const examAlerts = alerts.key === examId ? alerts.list : []
  const cams = useLiveFeeds(running ? examId : null)

  const canWatch = (s) => running && s.state === 'writing' && cams.online.has(s.student_id)
  function openCamera(s) {
    if (!cams.feeds[s.student_id]) cams.watch(s.student_id)
    document.getElementById('live-cameras')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  async function act(fn, done) {
    setBusy(true)
    setError('')
    version.current += 1
    try {
      const res = await fn()
      if (res?.exam && res?.students) setRoom(stamped(examId, res))
      setNotice(done)
      return res
    } catch (err) {
      setError(err?.message || 'That did not work. Try again.')
      return null
    } finally {
      setBusy(false)
    }
  }

  const extendAll = () => act(() => live.extendTime(examId, allExtra), `Everyone has ${allExtra} more minutes. Their timers update within a few seconds.`)
  const extendOne = (s, minutes) => {
    setTimeFor(null)
    return act(() => live.extendTime(examId, minutes, s.student_id), `${s.name} has ${minutes} more minutes.`)
  }
  async function endNow() {
    setConfirmEnd(false)
    await act(() => live.endExam(examId), 'The exam has ended. Open papers are being submitted with the answers saved so far.')
    setExams(prev => prev?.map(e => (e.id === examId ? { ...e, status: 'completed' } : e)))
  }
  async function send(e) {
    e.preventDefault()
    const text = message.trim()
    if (!text) return
    const to = messageTo ? students.find(s => String(s.student_id) === messageTo) : null
    const sent = await act(() => live.sendMessage(examId, text, to ? to.student_id : null), to ? `Sent to ${to.name}.` : 'Sent to everyone.')
    if (sent) { setMessage(''); load() }
  }
  async function reply(q, text, toEveryone) {
    const sent = await act(() => live.sendMessage(examId, text, toEveryone ? null : q.student_id, q.id),
      toEveryone ? 'Your answer was sent to everyone.' : `Your answer was sent to ${q.student_name}.`)
    if (sent) load()
    return Boolean(sent)
  }
  const markSeen = (q) => act(() => live.markQuestionSeen(examId, q.id), `${q.student_name} can see that you read the question.`)
  async function falseAlarm(ev, dismissed) {
    const res = await act(() => live.setFalseAlarm(ev.id, dismissed), dismissed
      ? `Marked as a false alarm. ${ev.student_name}'s risk score no longer counts it.`
      : 'The alert counts again.')
    if (res) load()
  }

  return (
    <TeacherShell page={page} setPage={setPage} title="Live Exam Control Room">
      <div className="mb-lg flex flex-wrap justify-between items-end gap-md">
        <div>
          <h1 className="text-4xl font-extrabold text-primary">Live Exam Control</h1>
          <p className="text-on-surface-variant">See who is writing, give extra time, message students and end the exam.</p>
        </div>
        {exams?.length > 0 && (
          <label className="flex items-center gap-sm text-sm text-on-surface-variant">
            Exam
            <select value={examId || ''} onChange={e => { setExamId(Number(e.target.value)); setNotice(''); setConfirmEnd(false) }}
              className="px-md py-sm border border-outline-variant rounded-lg bg-surface text-on-surface max-w-sm">
              {exams.map(e => <option key={e.id} value={e.id}>{examLabel(e)}</option>)}
            </select>
          </label>
        )}
      </div>

      {error && <div className="mb-md p-md bg-error-container text-error rounded-lg" role="alert">{error}</div>}
      {notice && <div className="mb-md p-md bg-surface-container-high text-on-surface rounded-lg" role="status">{notice}</div>}

      {exams && exams.length === 0 ? (
        <div className="card p-xl text-center text-on-surface-variant">
          <Icon className="text-4xl mb-sm">event_available</Icon>
          <p className="font-bold text-primary">No exam is running or coming up</p>
          <p className="text-sm mt-xs">Exams appear here when they are scheduled, and stay for 12 hours after they close.</p>
        </div>
      ) : !exam ? (
        <p className="text-center text-on-surface-variant py-xl">Loading the live room...</p>
      ) : (
        <>
          <section className="card p-md mb-lg flex flex-wrap items-center justify-between gap-md">
            <div>
              <p className="text-lg font-bold text-primary">{exam.title}</p>
              <p className="text-sm text-on-surface-variant">
                {exam.ended_at ? `Ended at ${clock(exam.ended_at)}`
                  : exam.status === 'active' ? `Running. Closes at ${clock(exam.closes_at)}`
                    : exam.status === 'scheduled' ? `Starts at ${clock(exam.start_time)}, closes at ${clock(exam.closes_at)}`
                      : `Closed at ${clock(exam.closes_at)}`}
                {exam.extra_minutes > 0 && !exam.ended_at && `, including ${exam.extra_minutes} extra minutes for everyone`}
              </p>
            </div>
            {running && (
              <div className="flex flex-wrap items-center gap-sm">
                <label className="text-sm text-on-surface-variant flex items-center gap-xs">
                  Give everyone
                  <select value={allExtra} onChange={e => setAllExtra(Number(e.target.value))} className="px-sm py-xs border border-outline-variant rounded-lg bg-surface text-on-surface">
                    {EXTRA_CHOICES.map(m => <option key={m} value={m}>{m} more minutes</option>)}
                  </select>
                </label>
                <button type="button" onClick={extendAll} disabled={busy} className="btn-primary px-md py-sm text-sm flex items-center gap-xs">
                  <Icon className="text-base">more_time</Icon>Add time
                </button>
                {confirmEnd ? (
                  <span className="flex items-center gap-sm rounded-lg border border-error p-xs pl-sm">
                    <span className="text-sm text-error font-bold">End for everyone now?</span>
                    <button type="button" onClick={endNow} disabled={busy} className="px-sm py-xs rounded-md bg-error text-white text-sm font-bold">End exam</button>
                    <button type="button" onClick={() => setConfirmEnd(false)} className="px-sm py-xs text-sm font-bold text-on-surface-variant">Keep it running</button>
                  </span>
                ) : (
                  <button type="button" onClick={() => setConfirmEnd(true)} className="px-md py-sm border border-error text-error rounded-lg text-sm font-bold hover:bg-error/10 flex items-center gap-xs">
                    <Icon className="text-base">timer_off</Icon>End exam now
                  </button>
                )}
              </div>
            )}
          </section>
          {confirmEnd && (
            <p className="-mt-md mb-lg text-sm text-on-surface-variant">
              Students who are writing get their papers submitted with the answers saved so far. Students who haven't started can no longer start.
            </p>
          )}

          <div className="grid grid-cols-2 md:grid-cols-4 gap-gutter mb-lg">
            <StatCard label="Writing" value={String(exam.writing)} icon="edit_note" />
            <StatCard label="Not started" value={String(exam.not_started)} icon="schedule" />
            <StatCard label="Submitted" value={String(exam.submitted)} icon="task_alt" />
            <StatCard label="With alerts" value={String(flagged)} icon="flag" />
          </div>

          <StudentQuestions questions={data.questions || []} canReply={running} busy={busy} onReply={reply} onSeen={markSeen} />

          {running && (
            <LiveCameras examId={examId} students={students} {...cams}
              onSaved={load} onNotice={(t) => { setError(''); setNotice(t) }} onError={setError} />
          )}

          <div className="grid 2xl:grid-cols-[1fr_380px] gap-gutter">
            <section className="card p-md min-w-0">
              <div className="flex justify-between items-center mb-md">
                <h2 className="text-xl font-bold text-primary">Students ({exam.assigned})</h2>
                <span className="text-xs text-on-surface-variant">Updates every 5 seconds</span>
              </div>
              {students.length === 0 ? (
                <p className="text-center text-on-surface-variant py-xl">No students are assigned to this exam.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-outline-variant text-left text-on-surface-variant text-xs">
                        <th className="pb-sm font-bold">Student</th>
                        <th className="pb-sm font-bold">Status</th>
                        <th className="pb-sm font-bold">Time left</th>
                        <th className="pb-sm font-bold">Answers</th>
                        <th className="pb-sm font-bold">Risk</th>
                        <th className="pb-sm font-bold text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {students.map(s => {
                        const st = STATES[s.state] || STATES.not_started
                        const left = s.time_left_seconds == null ? null : s.time_left_seconds - elapsed
                        const canExtend = !exam.ended_at && ((s.state === 'writing' && left > 0) || (s.state === 'not_started' && exam.status !== 'completed'))
                        return (
                          <tr key={s.student_id} className="border-b border-outline-variant align-top">
                            <td className="py-sm pr-sm">
                              {canWatch(s)
                                ? <button type="button" onClick={() => openCamera(s)} title="Watch their camera" className="font-bold text-primary text-left hover:underline">{s.name}</button>
                                : <p className="font-bold text-primary">{s.name}</p>}
                              <p className="text-xs text-on-surface-variant">{s.email}</p>
                            </td>
                            <td className="py-sm pr-sm">
                              <span className={`inline-flex items-center gap-xs font-bold ${st.tone}`}><Icon className="text-base">{st.icon}</Icon>{st.label}</span>
                              {s.state === 'submitted' && s.submitted_at && <p className="text-xs text-on-surface-variant">at {clock(s.submitted_at)}</p>}
                            </td>
                            <td className="py-sm pr-sm whitespace-nowrap">
                              {s.state === 'writing' ? (
                                <span className={`font-mono font-bold ${left <= 300 ? 'text-error' : 'text-on-surface'}`}>{left > 0 ? duration(left) : 'Submitting...'}</span>
                              ) : <span className="text-on-surface-variant">—</span>}
                              {s.extra_minutes > 0 && <p className="text-xs text-on-surface-variant">+{s.extra_minutes} min given</p>}
                            </td>
                            <td className="py-sm pr-sm">
                              {s.state === 'not_started' || s.state === 'absent' ? <span className="text-on-surface-variant">—</span> : (
                                <>
                                  <p>{s.answered} of {s.total_questions}</p>
                                  {s.last_saved_at && <p className="text-xs text-on-surface-variant">saved {ago(s.last_saved_at, now)}</p>}
                                </>
                              )}
                            </td>
                            <td className="py-sm pr-sm">
                              {s.risk_score == null ? <span className="text-on-surface-variant">—</span> : (
                                <>
                                  <p className="capitalize">{s.risk_level} ({Math.round(s.risk_score)})</p>
                                  {s.open_alerts > 0 && <p className="text-xs font-bold text-error flex items-center gap-1"><Icon className="text-sm">flag</Icon>{s.open_alerts} alert{s.open_alerts === 1 ? '' : 's'}</p>}
                                </>
                              )}
                            </td>
                            <td className="py-sm text-right whitespace-nowrap">
                              {timeFor === s.student_id ? (
                                <span className="inline-flex items-center gap-xs">
                                  {[5, 10, 15].map(m => (
                                    <button key={m} type="button" disabled={busy} onClick={() => extendOne(s, m)} className="px-sm py-xs border border-outline-variant rounded-md text-xs font-bold hover:bg-surface-container-high">+{m}</button>
                                  ))}
                                  <button type="button" onClick={() => setTimeFor(null)} aria-label="Close" className="p-1 text-on-surface-variant"><Icon className="text-base">close</Icon></button>
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-sm">
                                  {canExtend && <button type="button" onClick={() => setTimeFor(s.student_id)} className="text-xs font-bold text-secondary hover:underline">Extra time</button>}
                                  {running && s.state === 'writing' && (canWatch(s)
                                    ? <button type="button" onClick={() => openCamera(s)} className="text-xs font-bold text-secondary hover:underline">{cams.feeds[s.student_id] ? 'Watching' : 'Watch'}</button>
                                    : <span className="text-xs text-on-surface-variant" title="Their exam page is not connected for live camera">No camera</span>)}
                                  {running && <button type="button" onClick={() => { setMessageTo(String(s.student_id)); document.getElementById('live-message')?.focus() }} className="text-xs font-bold text-secondary hover:underline">Message</button>}
                                  {s.state !== 'not_started' && s.state !== 'absent' && (
                                    <button type="button" onClick={() => setPage('monitoring', { examId, studentId: s.student_id, studentName: s.name })} className="text-xs font-bold text-secondary hover:underline">Details</button>
                                  )}
                                </span>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <div className="grid md:grid-cols-2 2xl:grid-cols-1 gap-gutter content-start min-w-0">
              <section className="card p-md">
                <h2 className="text-lg font-bold text-primary mb-sm">Message students</h2>
                {running || exam.status === 'scheduled' ? (
                  <form onSubmit={send} className="space-y-sm">
                    <label className="block text-xs font-bold text-on-surface-variant">
                      To
                      <select value={messageTo} onChange={e => setMessageTo(e.target.value)} className="input mt-xs text-sm">
                        <option value="">Everyone in this exam</option>
                        {students.map(s => <option key={s.student_id} value={s.student_id}>{s.name}</option>)}
                      </select>
                    </label>
                    <textarea id="live-message" value={message} onChange={e => setMessage(e.target.value)} maxLength={500} rows={3}
                      placeholder="e.g. In question 5, option C should read 42." aria-label="Message" className="input text-sm" />
                    <div className="flex items-center justify-between">
                      <span className="text-xs text-on-surface-variant">{message.length}/500. Shows on their exam screen.</span>
                      <button type="submit" disabled={busy || !message.trim()} className="btn-primary px-md py-sm text-sm disabled:opacity-50">Send</button>
                    </div>
                  </form>
                ) : <p className="text-sm text-on-surface-variant">Messages can be sent while the exam is coming up or running.</p>}
                {data.messages.length > 0 && (
                  <ul className="mt-md space-y-xs max-h-48 overflow-y-auto">
                    {[...data.messages].reverse().map(m => (
                      <li key={m.id} className="text-sm p-sm rounded-lg bg-surface-container-low">
                        <p className="text-xs text-on-surface-variant">{clock(m.created_at)}, {m.reply_to_id ? 'answer ' : ''}to {m.student_name || 'everyone'}</p>
                        <p className="text-on-surface">{m.text}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="card p-md">
                <div className="flex justify-between items-center mb-sm">
                  <h2 className="text-lg font-bold text-primary">Recent alerts</h2>
                  <button type="button" onClick={() => setPage('alerts')} className="text-xs font-bold text-secondary hover:underline">All alerts</button>
                </div>
                {examAlerts.length === 0 ? (
                  <p className="text-sm text-on-surface-variant">No alerts so far.</p>
                ) : (
                  <ul className="space-y-sm max-h-[28rem] overflow-y-auto">
                    {examAlerts.slice(0, 12).map(ev => (
                      <li key={ev.id} className={`flex gap-sm p-sm rounded-lg border border-outline-variant ${ev.dismissed_at ? 'opacity-60' : ''}`}>
                        {ev.screenshot_url ? (
                          <button type="button" onClick={() => setSnapshot(ev)} className="shrink-0 rounded-md focus-visible:ring-2 focus-visible:ring-secondary-container" aria-label={`Show the snapshot: ${eventName(ev.event_type)}, ${ev.student_name}`}>
                            <img src={ev.screenshot_url} alt="" className="w-16 h-12 object-cover rounded-md bg-surface-container-high" />
                          </button>
                        ) : (
                          <div className="w-16 h-12 shrink-0 rounded-md bg-surface-container-high grid place-items-center text-on-surface-variant" title="No snapshot"><Icon className="text-base">no_photography</Icon></div>
                        )}
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-bold text-primary truncate">{ev.student_name}</p>
                          <p className="text-xs text-on-surface-variant">
                            {eventName(ev.event_type)}{ev.event_type !== 'teacher_snapshot' && <>, <span className="capitalize">{ev.severity}</span></>}, {clock(ev.created_at)}
                          </p>
                          {ev.event_type === 'teacher_snapshot' ? (
                            ev.description && <p className="text-xs text-on-surface-variant truncate" title={ev.description}>{ev.description}</p>
                          ) : ev.dismissed_at ? (
                            <p className="text-xs">False alarm. <button type="button" onClick={() => falseAlarm(ev, false)} disabled={busy} className="font-bold text-secondary hover:underline">Undo</button></p>
                          ) : (
                            <button type="button" onClick={() => falseAlarm(ev, true)} disabled={busy} className="text-xs font-bold text-secondary hover:underline">False alarm</button>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </div>
        </>
      )}

      {snapshot && (
        <div className="fixed inset-0 z-50 bg-black/60 grid place-items-center p-md" role="dialog" aria-modal="true" aria-label="Alert snapshot" onClick={() => setSnapshot(null)}>
          <div className="card p-md max-w-2xl w-full" onClick={e => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-md mb-sm">
              <div>
                <p className="font-bold text-primary">{snapshot.student_name}: {eventName(snapshot.event_type)}</p>
                <p className="text-xs text-on-surface-variant">{clock(snapshot.created_at)}{snapshot.description ? `. ${snapshot.description}` : ''}</p>
              </div>
              <button type="button" onClick={() => setSnapshot(null)} autoFocus aria-label="Close" className="p-1 rounded-md text-on-surface-variant hover:bg-surface-container-high"><Icon>close</Icon></button>
            </div>
            <img src={snapshot.screenshot_url} alt={`Webcam snapshot of ${snapshot.student_name}`} className="w-full rounded-lg bg-surface-container-high" />
            {!snapshot.dismissed_at && snapshot.event_type !== 'teacher_snapshot' && (
              <div className="flex justify-end mt-sm">
                <button type="button" onClick={() => { falseAlarm(snapshot, true); setSnapshot(null) }} className="px-md py-sm border border-outline-variant rounded-lg text-sm font-bold text-on-surface-variant hover:bg-surface-container-high">Mark as false alarm</button>
              </div>
            )}
          </div>
        </div>
      )}
    </TeacherShell>
  )
}
