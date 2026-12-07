import Icon from './Icon.jsx';
import { countdown, examTimes } from '../utils/examTiming.js';

// "Opens in 12 min", "Open now", "Writing, 20 min left"
export function ExamCountdown({ exam, className = '' }) {
  const live = exam.state !== 'upcoming';
  const soon = !live && exam.secondsLeft < 3600;
  const text = exam.state === 'in_progress' ? `Writing, ${countdown(exam.secondsLeft)} left`
    : exam.state === 'open' ? 'Open now'
      : exam.secondsLeft <= 0 ? 'Opening now' : `Opens in ${countdown(exam.secondsLeft)}`;
  const tone = live ? 'bg-error-container text-error' : soon ? 'bg-primary text-on-primary' : 'bg-surface-container-high text-on-surface-variant';
  return <span className={`pill text-xs font-bold shrink-0 tabular-nums ${tone} ${className}`}>{text}</span>;
}

// When the exam opens, the latest a student can start, and when it closes.
export function ExamTimes({ exam, className = '' }) {
  const t = examTimes(exam);
  const item = (label, value) => (
    <div>
      <dt className="text-xs text-on-surface-variant">{label}</dt>
      <dd className="text-sm font-bold text-on-surface">{value}</dd>
    </div>
  );
  return (
    <div className={className}>
      <dl className="flex flex-wrap gap-x-lg gap-y-xs">
        {item(exam.state === 'upcoming' ? 'Opens' : 'Opened', t.opens)}
        {exam.state !== 'in_progress' && !t.noLateEntry && item('Start before', t.latestStart)}
        {item('Closes', t.closes)}
      </dl>
      {t.note && exam.state !== 'in_progress' && (
        <p className="mt-xs text-sm text-on-surface flex items-start gap-xs">
          <Icon name="info" className="text-base mt-0.5 shrink-0 text-on-surface-variant" />{t.note}
        </p>
      )}
    </div>
  );
}
