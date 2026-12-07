import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import Icon from '../../../components/Icon.jsx';
import { api } from '../../../services/api.js';

export default function Result() {
  // From a link (My Exams, dashboard) or, straight after submitting, the exam just taken.
  const [params] = useSearchParams();
  const fromLink = params.get('exam');
  const activeExamId = /^\d+$/.test(fromLink || '') ? fromLink : localStorage.getItem('active_exam_id');
  const [loading, setLoading] = useState(Boolean(activeExamId));
  const [result, setResult] = useState(null);
  const [error, setError] = useState(activeExamId ? null : 'No exam selected. Open the result from your exam list.');
  const [examTitle, setExamTitle] = useState('');

  useEffect(() => {
    if (!activeExamId) return;

    api.get(`/exams/${activeExamId}`)
      .then(exam => setExamTitle(exam?.title || ''))
      .catch(() => {});

    api.get(`/students/exams/${activeExamId}/my-submission`)
      .then(res => {
        setResult(res);
      })
      .catch(err => {
        // Never show a made-up score: tell the student what happened instead.
        console.warn("Failed to load result:", err);
        const msg = err?.message || '';
        if (msg.includes('not been published')) {
          setError('Your results have not been published yet. Please check back after your teacher releases them.');
        } else if (err?.status === 404) {
          setError('No submission was found for this exam.');
        } else {
          setError('Your result could not be loaded right now. Your submission is safe. Please try again later.');
        }
      })
      .finally(() => {
        setLoading(false);
      });
  }, [activeExamId]);

  if (loading) {
    return (
      <main className="min-h-screen bg-surface p-gutter flex items-center justify-center font-sans">
        <div className="text-center space-y-md">
          <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-on-surface-variant font-medium">Loading your result...</p>
        </div>
      </main>
    );
  }

  if (error || !result) {
    return (
      <main className="min-h-screen bg-surface p-gutter flex items-center justify-center font-sans">
        <section className="max-w-md w-full bg-surface-container-lowest border border-outline-variant rounded-2xl p-gutter text-center space-y-md shadow-xl">
          <Icon name="error" className="text-error text-[56px]" fill />
          <h2 className="text-headline-lg font-bold text-error">Result not available</h2>
          <p className="text-on-surface-variant text-sm">{error || "Could not retrieve the exam results."}</p>
          <Link to="/student/exams?tab=past" className="w-full h-12 bg-primary text-on-primary rounded-lg flex items-center justify-center font-bold shadow-md hover:opacity-90">
            Back to my exams
          </Link>
        </section>
      </main>
    );
  }

  // Missing values show as a dash; a made-up 0% or 100% would mislead.
  const scoreValue = result.score_percentage != null ? `${result.score_percentage}%` : '—';
  const correctValue = result.correct_count != null ? `${result.correct_count}/${result.total_questions}` : '—';
  const integrityValue = result.integrity_percentage != null ? `${Math.round(result.integrity_percentage)}%` : '—';
  const pending = result.pending_review_count || 0;
  const unanswered = Math.max(0, (result.total_questions || 0) - (result.answered_count || 0));

  return (
    <main className="min-h-screen bg-surface p-gutter flex items-center justify-center font-sans">
      <section className="max-w-3xl w-full bg-surface-container-lowest border border-outline-variant rounded-2xl p-gutter shadow-sm space-y-lg">
        <div className="text-center">
          <Icon name="military_tech" className="text-secondary text-[64px]" fill />
          <h1 className="text-headline-lg text-primary font-bold">Your result</h1>
          {examTitle && <p className="text-on-surface-variant mt-xs">{examTitle}</p>}
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-md">
          <Metric label="Score" value={scoreValue} desc={pending > 0 ? 'May change after review' : 'Of total marks'} icon="grade" />
          <Metric label="Correct" value={correctValue} desc={unanswered > 0 ? `${unanswered} left unanswered` : 'Questions answered correctly'} icon="task_alt" />
          <Metric label="Integrity" value={integrityValue} desc="From proctoring alerts" icon="security" />
        </div>
        {pending > 0 && (
          <div className="flex items-start gap-sm p-md rounded-xl bg-secondary-fixed/30 border border-secondary/20" role="note">
            <Icon name="rate_review" className="text-secondary shrink-0" />
            <p className="text-on-surface text-label-md">
              {pending === 1 ? '1 written answer is' : `${pending} written answers are`} waiting for your teacher to check.
              The score above uses the automatic check for now and may go up or down once your teacher marks them.
            </p>
          </div>
        )}
        {result.answer_review && result.answer_review !== 'none' ? (
          <AnswerReview examId={activeExamId} />
        ) : result.feedback?.length > 0 && (
          <section aria-labelledby="feedback-title" className="space-y-sm">
            <h2 id="feedback-title" className="text-headline-sm font-bold text-on-surface">From your teacher</h2>
            <ul className="space-y-sm">
              {result.feedback.map(f => (
                <li key={f.question_number} className="p-md rounded-xl border border-outline-variant bg-surface-container-low">
                  <div className="flex items-start justify-between gap-md">
                    <p className="text-on-surface font-bold">Q{f.question_number}. {f.question_text}</p>
                    {f.teacher_marks != null && (
                      <span className="shrink-0 text-label-md font-bold text-primary">{f.teacher_marks} / {f.max_marks}</span>
                    )}
                  </div>
                  {f.teacher_comment && <p className="text-on-surface-variant mt-xs whitespace-pre-wrap">{f.teacher_comment}</p>}
                </li>
              ))}
            </ul>
          </section>
        )}
        <div className="flex flex-col sm:flex-row gap-sm">
          <Link to="/student/exams?tab=past" className="flex-1 h-12 bg-primary text-on-primary rounded-lg flex items-center justify-center font-bold hover:opacity-90">
            All my results
          </Link>
          <Link to="/student/dashboard" className="flex-1 h-12 border border-outline-variant text-primary rounded-lg flex items-center justify-center font-bold hover:bg-surface-container-low">
            Dashboard
          </Link>
        </div>
      </section>
    </main>
  );
}

const VERDICT = {
  correct: { label: 'Correct', icon: 'check_circle', tone: 'text-tertiary' },
  wrong: { label: 'Wrong', icon: 'cancel', tone: 'text-error' },
  partial: { label: 'Part marks', icon: 'contrast', tone: 'text-secondary' },
  unanswered: { label: 'Not answered', icon: 'radio_button_unchecked', tone: 'text-on-surface-variant' },
  pending: { label: 'Waiting for your teacher to mark', icon: 'hourglass_top', tone: 'text-secondary' },
};
const same = (a, b) => (a ?? '').toString().trim().toLowerCase() === (b ?? '').toString().trim().toLowerCase();
const num = (n) => (Number.isInteger(n) ? n : Number(n).toFixed(1));

// The student's paper question by question: what they answered, the marks,
// and (if the teacher allows it) the correct answer.
function AnswerReview({ examId }) {
  const [review, setReview] = useState(null);
  const [error, setError] = useState('');
  const [mistakesOnly, setMistakesOnly] = useState(false);

  useEffect(() => {
    api.get(`/students/exams/${examId}/review`)
      .then(setReview)
      .catch(err => setError(err?.message || 'Your answers could not be loaded.'));
  }, [examId]);

  if (error) return <p className="text-sm text-on-surface-variant" role="status">{error}</p>;
  if (!review) return <p className="text-sm text-on-surface-variant" role="status">Loading your answers...</p>;

  const full = review.mode === 'full';
  const mistakes = review.questions.filter(q => q.verdict === 'wrong' || q.verdict === 'partial' || q.verdict === 'unanswered');
  const shown = mistakesOnly ? mistakes : review.questions;

  return (
    <section aria-labelledby="review-title" className="space-y-sm">
      <div className="flex flex-wrap items-end justify-between gap-sm">
        <div>
          <h2 id="review-title" className="text-headline-sm font-bold text-on-surface">Your answers</h2>
          <p className="text-label-md text-on-surface-variant">
            {num(review.earned_marks)} of {num(review.total_marks)} marks.{full ? '' : ' Your teacher has not shared the correct answers for this exam.'}
          </p>
        </div>
        {mistakes.length > 0 && (
          <label className="flex items-center gap-xs text-label-md font-bold text-on-surface-variant cursor-pointer">
            <input type="checkbox" checked={mistakesOnly} onChange={e => setMistakesOnly(e.target.checked)} className="accent-primary w-4 h-4" />
            Only the {mistakes.length} I lost marks on
          </label>
        )}
      </div>
      <ol className="space-y-sm">
        {shown.map(q => {
          const v = VERDICT[q.verdict] || VERDICT.wrong;
          return (
            <li key={q.number} className="p-md rounded-xl border border-outline-variant bg-surface-container-low space-y-sm">
              <div className="flex items-start justify-between gap-md">
                <p className="text-on-surface font-bold whitespace-pre-wrap">Q{q.number}. {q.question_text}</p>
                <span className="shrink-0 text-label-md font-bold text-primary">{q.earned == null ? '—' : num(q.earned)} / {num(q.marks)}</span>
              </div>
              <p className={`flex items-center gap-xs text-label-md font-bold ${v.tone}`}>
                <Icon name={v.icon} fill={q.verdict === 'correct' || q.verdict === 'wrong'} />{v.label}
              </p>

              {q.options ? (
                <ul className="space-y-xs">
                  {q.options.map((opt, i) => {
                    const mine = same(opt, q.your_answer);
                    const right = full && same(opt, q.correct_answer);
                    return (
                      <li key={i} className={`flex items-center justify-between gap-sm px-sm py-xs rounded-lg border text-sm ${
                        right ? 'border-tertiary bg-tertiary/10' : mine ? 'border-error bg-error-container/40' : 'border-outline-variant/60'}`}>
                        <span className="text-on-surface">{opt}</span>
                        <span className="shrink-0 text-label-sm font-bold">
                          {mine && <span className={right ? 'text-tertiary' : 'text-error'}>Your answer</span>}
                          {mine && right && ', '}
                          {right && <span className="text-tertiary">Correct answer</span>}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <div className="space-y-xs">
                  <div>
                    <p className="text-label-sm font-bold text-on-surface-variant">Your answer</p>
                    <p className="text-sm text-on-surface whitespace-pre-wrap">{q.your_answer || <span className="text-on-surface-variant">You left this blank.</span>}</p>
                  </div>
                  {full && q.correct_answer && (
                    <div>
                      <p className="text-label-sm font-bold text-tertiary">Model answer</p>
                      <p className="text-sm text-on-surface whitespace-pre-wrap">{q.correct_answer}</p>
                    </div>
                  )}
                </div>
              )}

              {q.options && q.your_answer && !q.options.some(o => same(o, q.your_answer)) && (
                <p className="text-sm text-on-surface-variant">Your answer: {q.your_answer}</p>
              )}
              {full && q.explanation && (
                <p className="text-sm text-on-surface-variant"><span className="font-bold text-on-surface">Why: </span>{q.explanation}</p>
              )}
              {q.teacher_comment && (
                <p className="text-sm text-on-surface border-l-2 border-secondary pl-sm whitespace-pre-wrap">
                  <span className="font-bold">Your teacher: </span>{q.teacher_comment}
                </p>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function Metric({ label, value, desc, icon }) { 
  return (
    <div className="p-md bg-surface-container-low rounded-xl text-center border border-outline-variant/30 flex flex-col items-center justify-center space-y-xs">
      <Icon name={icon} className="text-primary text-2xl" />
      <div>
        <p className="text-label-md text-on-surface-variant font-bold">{label}</p>
        <p className="text-headline-lg text-primary font-bold">{value}</p>
        <p className="text-label-sm text-on-surface-variant">{desc}</p>
      </div>
    </div>
  ); 
}
