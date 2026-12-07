import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import StudentLayout from '../../../components/StudentLayout.jsx';
import Icon from '../../../components/Icon.jsx';
import { ExamCountdown, ExamTimes } from '../../../components/ExamTiming.jsx';
import { useExamOverview } from '../../../hooks/useExamOverview.js';
import { CHECK_IN_MINUTES, dayTime } from '../../../utils/examTiming.js';
import { api } from '../../../services/api.js';

// Violations allowed before the exam is submitted automatically
// (matches the limit enforced in ExamInterface).
const MAX_VIOLATIONS = 5;

function buildRules(exam) {
  const rules = [];
  const devices = [exam.camera_required && 'webcam', exam.microphone_required && 'microphone'].filter(Boolean);
  if (devices.length) {
    rules.push({ icon: 'videocam', text: `Keep your ${devices.join(' and ')} on for the whole exam.` });
  }
  if (exam.fullscreen_required) {
    rules.push({ icon: 'fullscreen', text: 'The exam runs in fullscreen. Leaving fullscreen is recorded.' });
  }
  const tabLimit = exam.tab_switch_limit || 0;
  rules.push({
    icon: 'tab',
    text: tabLimit > 0
      ? `Stay on the exam window. Each switch to another tab or app is counted; at ${tabLimit} the exam is submitted for you.`
      : 'Stay on the exam window. Switching to another tab or app is recorded for your teacher.',
  });
  rules.push({
    icon: 'gavel',
    text: `Serious problems, such as opening developer tools${exam.camera_required ? ' or a phone or another person on camera' : ''}, count as violations. After ${MAX_VIOLATIONS} violations the exam is submitted for you.`,
  });
  if (exam.camera_required && (exam.phone_detection_enabled || exam.multiple_person_detection_enabled)) {
    rules.push({ icon: 'phone_iphone', text: 'Work alone, with no phone, books or notes in view of the camera.' });
  }
  rules.push({ icon: 'save', text: 'Answers save on this device as you go, so a dropped connection will not lose them.' });
  if (exam.negative_marking_enabled && exam.negative_marks_per_question > 0) {
    rules.push({
      icon: 'remove_circle',
      text: `Wrong multiple-choice answers lose ${exam.negative_marks_per_question} mark${exam.negative_marks_per_question === 1 ? '' : 's'}. Unanswered questions lose nothing.`,
    });
  }
  rules.push({ icon: 'timer', text: 'The timer keeps running if you close the page. Submit before it reaches zero.' });
  return rules;
}

const CLOSED = {
  submitted: { title: 'You have submitted this exam', text: 'Your result shows under Past in My Exams once your teacher releases it.' },
  missed: { title: 'This exam is closed for you', text: 'The time to start it has passed. Talk to your teacher if you could not join.' },
  cancelled: { title: 'This exam was cancelled', text: 'You do not need to do anything. Your teacher will tell you about a new date.' },
};

function Notice({ icon, title, children }) {
  return (
    <StudentLayout title="Exam Instructions">
      <div className="p-gutter max-w-2xl mx-auto text-center space-y-md">
        <Icon name={icon} className="text-on-surface-variant text-[48px]" />
        <h1 className="text-headline-md text-primary font-bold">{title}</h1>
        <p className="text-on-surface-variant">{children}</p>
        <Link
          to="/student/exams"
          className="inline-flex h-11 px-lg items-center gap-xs bg-primary text-on-primary rounded-lg font-bold hover:opacity-90"
        >
          <Icon name="arrow_back" /> Back to my exams
        </Link>
      </div>
    </StudentLayout>
  );
}

export default function ExamInstructions() {
  const navigate = useNavigate();
  const [activeExamId] = useState(() => localStorage.getItem('active_exam_id'));
  const [exam, setExam] = useState(null);
  const { exams } = useExamOverview();
  const [loading, setLoading] = useState(Boolean(activeExamId));
  const [error, setError] = useState('');

  useEffect(() => {
    if (!activeExamId) return;
    api.get(`/exams/${activeExamId}`)
      .then(setExam)
      .catch((err) => setError(err?.message || 'The exam details could not be loaded.'))
      .finally(() => setLoading(false));
  }, [activeExamId]);

  if (!activeExamId) {
    return (
      <Notice icon="assignment" title="No exam selected">
        Choose an exam from your list to see its instructions.
      </Notice>
    );
  }

  if (loading) {
    return (
      <StudentLayout title="Exam Instructions">
        <div className="text-center py-xl text-on-surface-variant" role="status">Loading exam instructions...</div>
      </StudentLayout>
    );
  }

  if (error || !exam) {
    return (
      <Notice icon="cloud_off" title="Could not load this exam">
        {error || 'The exam details could not be loaded.'} Check your connection and try again.
      </Notice>
    );
  }

  // Where this exam stands for the student (missing if that could not load).
  const mine = (exams || []).find(e => e.exam_id === exam.id);
  if (mine && CLOSED[mine.state]) {
    return <Notice icon="event_busy" title={CLOSED[mine.state].title}>{CLOSED[mine.state].text}</Notice>;
  }
  const tooEarly = mine?.state === 'upcoming' && mine.secondsLeft > CHECK_IN_MINUTES * 60;

  const rules = buildRules(exam);

  return (
    <StudentLayout title="Exam Instructions">
      <div className="p-gutter max-w-4xl mx-auto font-sans">
        <section className="bg-surface-container-lowest border border-outline-variant rounded-2xl p-gutter shadow-sm">
          <div className="flex items-start gap-md mb-md">
            <div className="w-14 h-14 shrink-0 rounded-xl bg-primary text-on-primary flex items-center justify-center">
              <Icon name="menu_book" />
            </div>
            <div className="min-w-0 flex-1">
              <h1 className="text-headline-lg text-primary font-bold break-words">{exam.title}</h1>
              <p className="text-on-surface-variant">{exam.subject}</p>
            </div>
            {mine && <ExamCountdown exam={mine} />}
          </div>

          {mine && <ExamTimes exam={mine} className="mb-md" />}

          <dl className="grid grid-cols-2 sm:grid-cols-3 gap-sm mb-md">
            <div className="p-sm rounded-lg bg-surface-container-low">
              <dt className="text-label-sm text-on-surface-variant">Duration</dt>
              <dd className="text-headline-sm font-bold">{exam.duration_minutes} min</dd>
            </div>
            <div className="p-sm rounded-lg bg-surface-container-low">
              <dt className="text-label-sm text-on-surface-variant">Total marks</dt>
              <dd className="text-headline-sm font-bold">{exam.total_marks}</dd>
            </div>
            {exam.passing_marks != null && (
              <div className="p-sm rounded-lg bg-surface-container-low">
                <dt className="text-label-sm text-on-surface-variant">Pass mark</dt>
                <dd className="text-headline-sm font-bold">{exam.passing_marks}</dd>
              </div>
            )}
          </dl>

          {exam.description && (
            <p className="mb-md text-on-surface whitespace-pre-line">{exam.description}</p>
          )}

          <h2 className="text-headline-sm font-bold text-primary mb-sm">Before you start</h2>
          <ul className="space-y-sm">
            {rules.map((rule) => (
              <li key={rule.text} className="flex items-start gap-sm p-sm bg-surface-container-low rounded-lg">
                <Icon name={rule.icon} className="text-primary shrink-0" />
                <span className="text-on-surface">{rule.text}</span>
              </li>
            ))}
          </ul>

          {tooEarly ? (
            <div className="mt-gutter p-md rounded-lg bg-surface-container-low flex flex-wrap items-center justify-between gap-md">
              <p className="text-on-surface flex-1 min-w-60">
                You can do the security check from {dayTime(new Date(mine.start_time).getTime() - CHECK_IN_MINUTES * 60000)}, {CHECK_IN_MINUTES} minutes before the exam opens. Until then, make sure your device works.
              </p>
              <Link to="/student/device-test" className="h-11 px-lg inline-flex items-center gap-xs bg-primary text-on-primary rounded-lg font-bold hover:opacity-90">
                <Icon name="videocam" /> Test my device
              </Link>
            </div>
          ) : (
            <>
              <button
                onClick={() => navigate('/student/exams/security-check')}
                className="w-full mt-gutter h-12 bg-primary text-on-primary rounded-lg flex items-center justify-center gap-xs font-bold hover:opacity-90 cursor-pointer"
              >
                Continue to security check <Icon name="arrow_forward" />
              </button>
              {mine?.state === 'upcoming' && (
                <p className="mt-sm text-center text-label-md text-on-surface-variant">After the check you wait for the exam to open. The questions show when the countdown ends.</p>
              )}
            </>
          )}
        </section>
      </div>
    </StudentLayout>
  );
}
