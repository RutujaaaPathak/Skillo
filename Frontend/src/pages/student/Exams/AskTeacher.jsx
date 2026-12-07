import { useState } from 'react';
import Icon from '../../../components/Icon.jsx';
import { api } from '../../../services/api.js';

const MAX = 500;

function status(q) {
  if (q.replies.length) return null;
  return q.handled_at ? 'Your teacher has read this.' : 'Sent. Waiting for your teacher.';
}

// The student's questions to the teacher, and a box to send a new one. Shown
// inside the question card, so the question stays in view while typing.
// `numberOf` gives a question's number on this student's own paper.
export default function AskTeacher({ examId, sessionToken, question, number, numberOf, asked, onAsked, text, setText, onClose }) {
  const [general, setGeneral] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');

  async function send(e) {
    e.preventDefault();
    if (!text.trim() || sending) return;
    setSending(true);
    setError('');
    try {
      onAsked(await api.post(`/students/exams/${examId}/ask`, {
        session_token: sessionToken, text: text.trim(), question_id: general ? null : question?.id ?? null,
      }));
      setText('');
    } catch (err) {
      setError(err?.status ? err.message : 'Not sent: you seem to be offline. Your text is kept, so try again in a moment.');
    } finally {
      setSending(false);
    }
  }

  return (
    <section id="ask-teacher" aria-label="Ask the teacher" className="mb-md rounded-xl border border-outline-variant bg-surface-container-low p-md">
      <div className="flex items-start justify-between gap-sm mb-sm">
        <div>
          <h2 className="text-label-md font-bold text-primary">Ask the teacher</h2>
          <p className="text-label-sm text-on-surface-variant">For unclear wording or a technical problem. Your timer keeps running, so carry on while you wait.</p>
        </div>
        <button type="button" onClick={onClose} aria-label="Close Ask the teacher" className="p-1 rounded-md text-on-surface-variant hover:bg-surface-container-high">
          <Icon name="close" />
        </button>
      </div>

      {asked.length > 0 && (
        <ul className="space-y-sm mb-md max-h-60 overflow-y-auto" aria-live="polite">
          {asked.map(q => (
            <li key={q.id} className="rounded-lg bg-surface border border-outline-variant p-sm">
              <p className="text-label-sm text-on-surface-variant">You asked{numberOf(q.question_id) ? ` about question ${numberOf(q.question_id)}` : ''}</p>
              <p className="text-label-md text-on-surface break-words whitespace-pre-line">{q.text}</p>
              {q.replies.map(r => (
                <div key={r.created_at} className="mt-xs pl-sm border-l-2 border-secondary">
                  <p className="text-label-sm text-on-surface-variant">Your teacher answered{r.to_everyone ? ' everyone' : ''}</p>
                  <p className="text-label-md font-bold text-on-surface break-words whitespace-pre-line">{r.text}</p>
                </div>
              ))}
              {status(q) && <p className="text-label-sm text-on-surface-variant mt-xs">{status(q)}</p>}
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={send} className="space-y-sm">
        <textarea
          value={text} onChange={e => setText(e.target.value)} maxLength={MAX} rows={3} autoFocus spellCheck={false}
          aria-label="Your question to the teacher" placeholder="e.g. Is the mass in grams or kilograms?"
          className="w-full p-sm rounded-lg border border-outline-variant bg-surface text-on-surface focus:border-secondary focus:outline-none resize-y"
        />
        {error && <p className="text-label-md text-error" role="alert">{error}</p>}
        <div className="flex flex-wrap items-center justify-between gap-sm">
          <label className="inline-flex items-center gap-xs text-label-md text-on-surface">
            <input type="checkbox" checked={!general} onChange={e => setGeneral(!e.target.checked)} />
            This is about question {number}
          </label>
          <div className="flex items-center gap-sm">
            <span className="text-label-sm text-on-surface-variant">{text.length}/{MAX}</span>
            <button type="submit" disabled={sending || !text.trim()} className="h-10 px-md bg-primary text-on-primary rounded-lg font-bold disabled:opacity-50">
              {sending ? 'Sending...' : 'Send question'}
            </button>
          </div>
        </div>
      </form>
    </section>
  );
}
