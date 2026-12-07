import { useEffect, useState } from 'react'
import { Icon } from '../../../components/TeacherShell.jsx'
import { practiceService } from '../../../services/practiceService.js'

const TYPES = { mcq: 'Multiple choice', short_answer: 'Short answer', long_answer: 'Long answer' }

function Topic({ topic, busy, onShare }) {
  const [open, setOpen] = useState(false)
  const shared = topic.questions.filter(q => q.shared).length
  const held = topic.questions.filter(q => q.shared && q.in_unfinished_exam).length
  const all = shared === topic.questions.length
  return (
    <li className="py-sm">
      <div className="flex items-center gap-md">
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex-1 min-w-0 flex items-center gap-xs text-left">
          <Icon>{open ? 'expand_less' : 'expand_more'}</Icon>
          <span className="min-w-0">
            <span className="block font-bold text-primary truncate">{topic.topic}</span>
            <span className="block text-sm text-on-surface-variant">
              {topic.subject}, {shared} of {topic.questions.length} shared{held > 0 && `, ${held} held back until the exam is over`}
            </span>
          </span>
        </button>
        <button type="button" disabled={busy} className="btn-secondary px-md py-xs text-sm disabled:opacity-50" aria-label={`${all ? 'Stop sharing' : 'Share all'}: ${topic.topic}`}
          onClick={() => onShare(topic.questions.map(q => q.id), !all)}>
          {all ? 'Stop sharing' : 'Share all'}
        </button>
      </div>
      {open && (
        <ul className="mt-sm ml-lg space-y-xs">
          {topic.questions.map(q => (
            <li key={q.id}>
              <label className="flex items-start gap-sm text-sm cursor-pointer">
                <input type="checkbox" className="mt-1 accent-primary" checked={q.shared} disabled={busy} onChange={e => onShare([q.id], e.target.checked)} />
                <span className="min-w-0">
                  <span className="block break-words">{q.question_text}</span>
                  <span className="text-on-surface-variant">{TYPES[q.question_type] || q.question_type}{q.in_unfinished_exam && ', in an exam that is not over'}</span>
                </span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

export default function PracticeSharingModal({ onClose }) {
  const [topics, setTopics] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let alive = true
    practiceService.sharing()
      .then(t => { if (alive) setTopics(t) })
      .catch(e => { if (alive) setError(e.message || 'Could not load your questions.') })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    const onKey = e => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  async function share(ids, shared) {
    setBusy(true)
    setError('')
    try { setTopics(await practiceService.share(ids, shared)) }
    catch (e) { setError(e.message || 'Could not save that.') }
    finally { setBusy(false) }
  }

  return (
    <div className="fixed inset-0 z-[100] bg-black/50 flex items-center justify-center p-md" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-labelledby="practice-title" onClick={e => e.stopPropagation()}
        className="bg-surface-container-lowest rounded-xl w-full max-w-2xl max-h-[85vh] flex flex-col">
        <div className="p-md border-b border-outline-variant flex items-start gap-md">
          <div className="flex-1">
            <h2 id="practice-title" className="text-xl font-bold text-primary">Share questions for practice</h2>
            <p className="text-sm text-on-surface-variant mt-xs">
              Students you have given an exam can practise with shared questions and see the answers. Don't share questions you are saving for a future exam. A question in an exam that is not over is held back automatically.
            </p>
          </div>
          <button type="button" autoFocus onClick={onClose} aria-label="Close" className="p-xs rounded hover:bg-surface-container-low"><Icon>close</Icon></button>
        </div>
        <div className="p-md overflow-y-auto">
          {error && <p role="alert" className="mb-sm p-sm rounded bg-error-container text-error text-sm">{error}</p>}
          {!topics ? (!error && <p className="text-on-surface-variant py-md text-center">Loading your questions...</p>)
            : topics.length === 0 ? <p className="text-on-surface-variant py-md text-center">Add questions to your bank first, then share them here.</p>
              : <ul className="divide-y divide-outline-variant">{topics.map(t => <Topic key={t.questions[0].id} topic={t} busy={busy} onShare={share} />)}</ul>}
        </div>
      </div>
    </div>
  )
}
