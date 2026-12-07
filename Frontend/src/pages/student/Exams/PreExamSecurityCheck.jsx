import { useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import StudentLayout from '../../../components/StudentLayout.jsx';
import Icon from '../../../components/Icon.jsx';
import SecurityDashboard from '../../../components/security/SecurityDashboard.jsx';
import { useExamOverview } from '../../../hooks/useExamOverview.js';
import { clockTime, countdown } from '../../../utils/examTiming.js';

// The check is done but the exam has not opened yet.
function Waiting({ exam }) {
  return (
    <section className="max-w-xl mx-auto text-center py-xl">
      <Icon name="check_circle" fill className="text-on-tertiary-container text-[48px]" />
      <h1 className="text-headline-lg font-bold text-primary mt-sm">You are checked in</h1>
      <p className="text-on-surface-variant mt-xs">{exam.title} opens at {clockTime(exam.start_time)}</p>
      <p className="text-[56px] leading-none font-bold text-on-surface tabular-nums my-lg" role="timer">
        {exam.secondsLeft > 0 ? countdown(exam.secondsLeft) : 'Opening'}
      </p>
      <p className="text-on-surface">
        Keep this page open. The exam starts by itself when the countdown ends, and your {exam.duration_minutes} minutes begin then.
      </p>
      <p className="text-label-md text-on-surface-variant mt-sm">If you close or refresh this page, you do the security check again.</p>
    </section>
  );
}

export default function PreExamSecurityCheck() {
  const navigate = useNavigate();
  const [examId] = useState(() => Number(localStorage.getItem('active_exam_id')));
  const { exams } = useExamOverview();
  const [checkedIn, setCheckedIn] = useState(false);
  const exam = (exams || []).find(e => e.exam_id === examId);
  const waiting = exam?.state === 'upcoming';

  // Straight into the exam if it is open, otherwise as soon as it opens.
  useEffect(() => {
    if (checkedIn && exams && !waiting) navigate('/student/exams/interface');
  }, [checkedIn, exams, waiting, navigate]);

  const handleComplete = () => {
    const el = document.documentElement;
    if (el.requestFullscreen) {
      el.requestFullscreen().catch(() => {}).finally(() => setCheckedIn(true));
    } else {
      setCheckedIn(true);
    }
  };

  return (
    <StudentLayout title="Pre-Exam Security Check">
      <div className="max-w-container-max mx-auto px-gutter py-md">
        {checkedIn && waiting ? <Waiting exam={exam} /> : (
          <>
            <div className="mb-md">
              <Link
                to="/student/exams/instructions"
                className="text-label-sm text-secondary hover:underline inline-flex items-center gap-xs"
              >
                &larr; Back to Instructions
              </Link>
            </div>
            <SecurityDashboard onComplete={handleComplete} />
          </>
        )}
      </div>
    </StudentLayout>
  );
}
