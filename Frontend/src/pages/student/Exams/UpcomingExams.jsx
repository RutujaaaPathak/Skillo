import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import StudentLayout from '../../../components/StudentLayout.jsx';
import Icon from '../../../components/Icon.jsx';
import { ExamCountdown, ExamTimes } from '../../../components/ExamTiming.jsx';
import { authService } from '../../../services/authService.js';
import { useAuth } from '../../../context/AuthContext.jsx';
import { useExamOverview } from '../../../hooks/useExamOverview.js';
import { chooseExam, needsText } from '../../../utils/examTiming.js';
import { loadDeviceTest } from '../../../utils/deviceTest.js';

const UPCOMING = ['in_progress', 'open', 'upcoming'];
const date = (d) => new Date(d).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
const marks = (n) => (Number.isInteger(n) ? n : Number(n).toFixed(1));

function UpcomingCard({ exam, locked, onOpen }) {
  const live = exam.state === 'open' || exam.state === 'in_progress';
  return (
    <li className={`bg-surface border rounded-xl p-md flex flex-col ${live ? 'border-primary' : 'border-outline-variant'}`}>
      <div className="flex items-start justify-between gap-sm mb-sm">
        <div className="min-w-0">
          <h3 className="text-lg font-bold text-primary">{exam.title}</h3>
          <p className="text-sm text-on-surface-variant">{exam.subject}{exam.teacher_name ? `, ${exam.teacher_name}` : ''}</p>
        </div>
        <ExamCountdown exam={exam} />
      </div>
      <ExamTimes exam={exam} className="mb-sm" />
      <ul className="text-sm text-on-surface-variant space-y-0.5 mb-md">
        <li className="flex gap-xs"><Icon name="timer" className="text-base mt-0.5" />{exam.duration_minutes} min, {exam.total_questions} question{exam.total_questions === 1 ? '' : 's'}, {exam.total_marks} marks</li>
        {exam.needs?.length > 0 && <li className="flex gap-xs"><Icon name="videocam" className="text-base mt-0.5" />Uses {needsText(exam.needs)}</li>}
      </ul>
      <button
        type="button"
        onClick={() => onOpen(exam)}
        disabled={locked}
        className={`mt-auto inline-flex h-10 px-md items-center justify-center gap-xs rounded-lg text-sm font-bold self-start ${
          locked ? 'bg-surface-container-high text-on-surface-variant cursor-not-allowed' : 'bg-primary text-on-primary hover:opacity-90'}`}
      >
        {locked ? <><Icon name="lock" />Profile required</>
          : exam.state === 'in_progress' ? 'Continue exam'
            : exam.state === 'open' ? 'Start exam' : 'View details'}
      </button>
    </li>
  );
}

// Link to the practice check, with how it went last time on this device.
function DeviceTestBanner() {
  const { user } = useAuth();
  const [last] = useState(() => loadDeviceTest(user?.id));
  const text = !last ? 'Find problems now, not when your exam starts. It takes about two minutes.'
    : last.ready ? `Everything worked on this device on ${date(last.at)}.`
      : last.problems ? `Needed fixing on ${date(last.at)}: ${last.problems}.` : `Not finished on ${date(last.at)}.`;
  return (
    <Link to="/student/device-test" className="mb-lg p-md rounded-xl border border-outline-variant bg-surface-container-lowest flex items-center gap-md hover:bg-surface-container-low focus-visible:outline-2 focus-visible:outline-primary">
      <Icon name={last?.ready ? 'check_circle' : 'videocam'} className={`text-2xl shrink-0 ${last?.ready ? 'text-on-tertiary-container' : 'text-primary'}`} />
      <span className="flex-1 min-w-0">
        <span className="block font-bold text-primary">{last ? 'Test my camera, microphone and browser again' : 'Test my camera, microphone and browser'}</span>
        <span className="block text-sm text-on-surface-variant">{text}</span>
      </span>
      <Icon name="chevron_right" className="text-on-surface-variant shrink-0" />
    </Link>
  );
}

function PastRow({ exam }) {
  const r = exam.result;
  let outcome;
  if (exam.state === 'missed') {
    outcome = <span className="text-sm font-bold text-on-surface-variant">Missed</span>;
  } else if (exam.state === 'cancelled') {
    outcome = <span className="text-sm font-bold text-on-surface-variant">Cancelled</span>;
  } else if (!r?.released) {
    outcome = <span className="text-sm text-on-surface-variant">Result not released yet</span>;
  } else if (r.score_percentage == null) {
    outcome = <span className="text-sm text-on-surface-variant">Being marked</span>;
  } else {
    outcome = (
      <div className="text-right">
        <p className="text-headline-sm font-bold text-primary">{Math.round(r.score_percentage)}%</p>
        <p className="text-xs text-on-surface-variant">
          {r.earned_marks != null && `${marks(r.earned_marks)} of ${marks(r.total_marks)} marks`}
          {r.passed != null && <span className={`ml-xs font-bold ${r.passed ? 'text-tertiary' : 'text-error'}`}>{r.passed ? 'Passed' : 'Not passed'}</span>}
        </p>
      </div>
    );
  }
  const openable = exam.state === 'submitted' && r?.released;
  const note = exam.state === 'cancelled'
    ? exam.cancellation_reason && `Reason: ${exam.cancellation_reason}`
    : exam.state === 'missed' ? 'You did not start this exam before it closed.'
      : r?.pending_review_count > 0 ? `${r.pending_review_count} written answer${r.pending_review_count === 1 ? '' : 's'} still to be marked by your teacher. The score may change.`
        : null;
  const body = (
    <>
      <div className="min-w-0 flex-1">
        <p className="font-bold text-primary truncate">{exam.title}</p>
        <p className="text-sm text-on-surface-variant">
          {exam.subject}, {exam.state === 'submitted' && exam.submitted_at ? `submitted ${date(exam.submitted_at)}` : date(exam.start_time)}
        </p>
        {note && <p className="text-xs text-on-surface-variant mt-xs">{note}</p>}
      </div>
      <div className="flex items-center gap-sm shrink-0">
        {outcome}
        {openable && <Icon name="chevron_right" className="text-on-surface-variant" />}
      </div>
    </>
  );
  return (
    <li>
      {openable ? (
        <Link to={`/student/exams/result?exam=${exam.exam_id}`} className="p-md flex items-center gap-md hover:bg-surface-container-low focus-visible:outline-2 focus-visible:outline-primary">
          {body}
        </Link>
      ) : <div className="p-md flex items-center gap-md">{body}</div>}
    </li>
  );
}

export default function UpcomingExams() {
  const navigate = useNavigate();
  const { key: visit } = useLocation(); // changes when a notification opens this page again
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') === 'past' ? 'past' : 'upcoming';
  const { exams, error } = useExamOverview(visit);
  const [completion, setCompletion] = useState(null);

  useEffect(() => {
    authService.getProfileCompletion().then(setCompletion).catch(() => setCompletion(null));
  }, [visit]);

  const locked = Boolean(completion && !completion.is_complete);
  const upcoming = (exams || []).filter(e => UPCOMING.includes(e.state));
  const past = (exams || []).filter(e => !UPCOMING.includes(e.state));
  const shown = tab === 'past' ? past : upcoming;

  function openExam(exam) {
    if (locked && exam.state !== 'in_progress') return;
    chooseExam(exam.exam_id);
    navigate('/student/exams/instructions');
  }

  const tabButton = (key, label, count) => (
    <button
      type="button" role="tab" aria-selected={tab === key} id={`tab-${key}`} aria-controls="exam-list"
      onClick={() => setParams(key === 'past' ? { tab: 'past' } : {}, { replace: true })}
      className={`px-md py-sm rounded-lg text-sm font-bold ${tab === key ? 'bg-primary text-on-primary' : 'text-on-surface-variant hover:bg-surface-container-high'}`}
    >
      {label}{exams ? ` (${count})` : ''}
    </button>
  );

  return (
    <StudentLayout title="My Exams">
      <div className="p-gutter max-w-container-max mx-auto">
        <div className="flex flex-wrap items-end justify-between gap-md mb-lg">
          <h2 className="text-headline-md font-bold text-primary">My Exams</h2>
          <div role="tablist" aria-label="Exams" className="flex gap-xs bg-surface-container-low p-xs rounded-xl border border-outline-variant">
            {tabButton('upcoming', 'Upcoming', upcoming.length)}
            {tabButton('past', 'Past', past.length)}
          </div>
        </div>

        {locked && tab === 'upcoming' && (
          <div className="mb-lg rounded-xl bg-secondary-container border border-secondary p-md flex items-start gap-md">
            <Icon name="error_outline" className="text-secondary text-xl mt-1" />
            <div className="flex-1">
              <p className="text-label-md font-bold text-secondary mb-xs">Complete your profile to take exams</p>
              <p className="text-body-sm text-on-secondary-container mb-sm">Missing: {completion.missing_fields.join(', ')}.</p>
              <Link to="/student/profile" className="inline-flex h-9 px-md items-center bg-secondary text-white rounded-lg text-label-sm font-bold hover:opacity-90 gap-xs">
                <Icon name="person" /> Complete profile
              </Link>
            </div>
          </div>
        )}

        {tab === 'upcoming' && <DeviceTestBanner />}

        {error && <p className="mb-md p-md rounded-lg bg-error-container text-error" role="alert">{error}</p>}

        <div id="exam-list" role="tabpanel" aria-labelledby={`tab-${tab}`}>
          {exams === null ? (
            <p className="text-center py-xl text-on-surface-variant">Loading your exams...</p>
          ) : shown.length === 0 ? (
            <div className="text-center py-xl">
              <Icon name={tab === 'past' ? 'history' : 'event_available'} className="text-on-surface-variant text-[48px] mb-md" />
              <h3 className="text-headline-sm text-primary font-bold mb-xs">{tab === 'past' ? 'No past exams yet' : 'No exams coming up'}</h3>
              <p className="text-on-surface-variant">
                {tab === 'past' ? 'Exams you have taken or missed will be listed here with their results.' : 'When your teacher assigns an exam, it shows here with its date and time.'}
              </p>
            </div>
          ) : tab === 'upcoming' ? (
            <ul className="grid md:grid-cols-2 gap-md">
              {shown.map(e => <UpcomingCard key={e.exam_id} exam={e} locked={locked && e.state !== 'in_progress'} onOpen={openExam} />)}
            </ul>
          ) : (
            <ul className="bg-surface border border-outline-variant rounded-xl divide-y divide-outline-variant overflow-hidden">
              {shown.map(e => <PastRow key={e.exam_id} exam={e} />)}
            </ul>
          )}
        </div>
      </div>
    </StudentLayout>
  );
}
