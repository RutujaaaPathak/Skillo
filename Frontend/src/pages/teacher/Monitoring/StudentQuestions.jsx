import { useState } from 'react'
import { Icon } from '../../../components/TeacherShell.jsx'

const clock = (d) => new Date(d).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

function Question({ q, canReply, busy, onReply, onSeen }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const waiting = !q.handled_at

  async function send(toEveryone) {
    if (await onReply(q, text.trim(), toEveryone)) { setText(''); setOpen(false) }
  }

  return (
    <li className={`p-md rounded-lg border ${waiting ? 'border-secondary bg-surface' : 'border-outline-variant bg-surface-container-low'}`}>
      <p className="text-xs text-on-surface-variant">
        <span className="text-sm font-bold text-primary">{q.student_name}</span>, {clock(q.created_at)}
      </p>
      <p className="text-on-surface break-words whitespace-pre-line mt-xs">{q.text}</p>
      {q.question_number && (
        <p className="text-xs text-on-surface-variant mt-xs line-clamp-2" title={q.question_text}>About question {q.question_number}: {q.question_text}</p>
      )}
      {q.replies.map(r => (
        <p key={r.created_at} className="mt-sm pl-sm border-l-2 border-outline-variant text-sm text-on-surface break-words whitespace-pre-line">
          <span className="block text-xs text-on-surface-variant">You answered {r.to_everyone ? 'everyone' : q.student_name}, {clock(r.created_at)}</span>
          {r.text}
        </p>
      ))}
      {!waiting && q.replies.length === 0 && <p className="text-xs text-on-surface-variant mt-xs">Marked as read at {clock(q.handled_at)}</p>}

      {canReply && (waiting || open) && (
        <div className="mt-sm space-y-sm">
          <textarea value={text} onChange={e => setText(e.target.value)} maxLength={500} rows={2} aria-label={`Answer to ${q.student_name}`}
            placeholder="Write an answer" className="input text-sm" />
          <div className="flex flex-wrap items-center gap-sm">
            <button type="button" disabled={busy || !text.trim()} onClick={() => send(false)} className="btn-primary px-md py-sm text-sm disabled:opacity-50">Answer {q.student_name}</button>
            <button type="button" disabled={busy || !text.trim()} onClick={() => send(true)} className="px-md py-sm border border-outline-variant rounded-lg text-sm font-bold text-primary hover:bg-surface-container-high disabled:opacity-50">Answer everyone</button>
            {waiting
              ? <button type="button" disabled={busy} onClick={() => onSeen(q)} className="text-xs font-bold text-secondary hover:underline">Mark as read</button>
              : <button type="button" onClick={() => setOpen(false)} className="text-xs font-bold text-on-surface-variant">Cancel</button>}
          </div>
        </div>
      )}
      {canReply && !waiting && !open && (
        <button type="button" onClick={() => setOpen(true)} className="mt-sm text-xs font-bold text-secondary hover:underline">{q.replies.length ? 'Add to the answer' : 'Answer'}</button>
      )}
    </li>
  )
}

// Questions students sent during the exam. Waiting ones come first, oldest at
// the top; answered ones fold away.
export default function StudentQuestions({ questions, ...rest }) {
  const waiting = questions.filter(q => !q.handled_at)
  const done = questions.filter(q => q.handled_at).reverse()
  if (questions.length === 0) return null
  const list = (items) => <ul className="grid lg:grid-cols-2 gap-sm items-start">{items.map(q => <Question key={q.id} q={q} {...rest} />)}</ul>
  return (
    <section id="student-questions" className="card p-md mb-lg" aria-label="Questions from students">
      <h2 className="text-xl font-bold text-primary flex items-center gap-sm mb-sm">
        <Icon>contact_support</Icon>Questions from students
        <span className="text-sm font-bold text-on-surface-variant" role="status">{waiting.length ? `${waiting.length} waiting` : 'none waiting'}</span>
      </h2>
      {waiting.length > 0 && list(waiting)}
      {waiting.length > 0 && rest.canReply && (
        <p className="text-xs text-on-surface-variant mt-sm">&ldquo;Answer everyone&rdquo; sends only your answer. The other students do not see who asked or what.</p>
      )}
      {done.length > 0 && (
        <details className={waiting.length ? 'mt-md' : ''}>
          <summary className="cursor-pointer text-sm font-bold text-secondary mb-sm">Answered or read ({done.length})</summary>
          {list(done)}
        </details>
      )}
    </section>
  )
}
