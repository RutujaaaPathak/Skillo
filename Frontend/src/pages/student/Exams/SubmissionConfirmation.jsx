import { Link, useLocation } from 'react-router-dom';
import Icon from '../../../components/Icon.jsx';

export default function SubmissionConfirmation() {
  const location = useLocation();
  const isAutoSubmitted = location.search.includes('auto=true');
  const syncFailed = location.search.includes('sync=failed');

  if (syncFailed) {
    return (
      <main className="min-h-screen bg-surface p-gutter flex items-center justify-center">
        <section className="max-w-[36rem] w-full bg-surface-container-lowest border border-outline-variant rounded-2xl p-gutter text-center shadow-xl space-y-md">
          <Icon name="cloud_off" className="text-warning text-[64px]" fill />
          <h1 className="text-headline-lg text-primary font-bold">Not submitted yet</h1>
          <p className="text-on-surface-variant">
            We couldn't reach the server, so your exam has not been submitted. Your answers are saved on this device.
            Reconnect to the internet, then go back to the exam and submit again before the deadline.
          </p>
          <div className="pt-md">
            <Link to="/student/exams/interface" className="h-12 px-lg w-full inline-flex items-center justify-center bg-primary text-on-primary rounded-lg font-bold hover:opacity-90 transition-opacity">
              Back to exam
            </Link>
          </div>
        </section>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-surface p-gutter flex items-center justify-center">
      <section className="max-w-[36rem] w-full bg-surface-container-lowest border border-outline-variant rounded-2xl p-gutter text-center shadow-xl space-y-md">
        {isAutoSubmitted ? (
          <>
            <Icon name="assignment_turned_in" className="text-warning text-[64px]" fill />
            <h1 className="text-headline-lg text-primary font-bold">Your exam was submitted for you</h1>
            <p className="text-on-surface-variant">
              Either the time ran out or a proctoring limit was reached (violations or tab switches). Everything you answered up to
              that point was submitted. Your teacher can see the proctoring alerts from this attempt.
            </p>
          </>
        ) : (
          <>
            <Icon name="task_alt" className="text-on-tertiary-container text-[64px]" fill />
            <h1 className="text-headline-lg text-primary font-bold">Exam submitted</h1>
            <p className="text-on-surface-variant">Your answers reached the server. You can close this page or check your result.</p>
          </>
        )}
        <div className="pt-md">
          <Link to="/student/exams/result" className="h-12 px-lg w-full inline-flex items-center justify-center bg-primary text-on-primary rounded-lg font-bold hover:opacity-90 transition-opacity">
            View result
          </Link>
        </div>
      </section>
    </main>
  );
}

