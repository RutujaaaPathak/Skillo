import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AdminLayout } from '../../../layouts/AdminLayout.jsx';
import { adminService } from '../../../services/adminService.js';
import { eventName } from '../../../utils/eventNames.js';
import { clockTime, dayTime } from '../../../utils/examTiming.js';
import { count } from '../Institution/institution.js';
import { primary } from '../People/people.js';
import ExamDialog from './ExamDialog.jsx';

const REFRESH_MS = 15000;
const list = 'bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant overflow-hidden';
const STATUS = {
  active: ['Running', 'bg-tertiary-fixed text-on-tertiary-fixed'],
  scheduled: ['Not open yet', 'bg-surface-container-high text-on-surface'],
  completed: ['Finished', 'bg-surface-container-high text-on-surface-variant'],
};

function today() {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const end = new Date(start);
  end.setDate(end.getDate() + 1);
  return [start, end];
}

// An exam that starts another day is shown with that day.
const time = (iso) => (new Date(iso).toDateString() === new Date().toDateString() ? clockTime(iso) : dayTime(iso));

function progress(e) {
  if (e.status === 'scheduled') return e.assigned > 0 && `${count(e.assigned, 'student')} assigned`;
  const absent = e.assigned - e.writing - e.submitted - e.not_started;
  return [
    e.writing > 0 && `${e.writing} writing`,
    `${e.submitted} submitted`,
    e.not_started > 0 && `${e.not_started} not started`,
    absent > 0 && `${absent} absent`,
  ].filter(Boolean).join(', ');
}

// What would stop this exam from working.
function missing(e) {
  if (e.status === 'completed') return '';
  return [!e.questions && 'no questions', !e.assigned && 'no students'].filter(Boolean).join(' and ');
}

function ExamRow({ exam, onOpen }) {
  const [label, colours] = STATUS[exam.status];
  return (
    <li>
      <button type="button" onClick={onOpen} className="w-full p-md text-left grid gap-x-md gap-y-xs items-center md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)_minmax(0,2fr)_8rem] hover:bg-surface-container-low focus-visible:outline-offset-[-2px]">
        <span className="min-w-0">
          <span className="block font-bold break-words">{exam.title}</span>
          <span className="block text-sm text-on-surface-variant break-words">{[exam.subject, exam.teacher, exam.institution].filter(Boolean).join(', ')}</span>
        </span>
        <span className="text-sm">{time(exam.start_time)} to {time(exam.closes_at)}</span>
        <span className="text-sm">
          <span className="block">{progress(exam)}</span>
          {exam.alerts > 0 && <span className="block font-bold text-error">{count(exam.alerts, 'alert')}</span>}
          {missing(exam) && <span className="block font-bold text-error">It has {missing(exam)}</span>}
        </span>
        <span className="md:text-right"><span className={`inline-block px-sm py-xs rounded-full text-sm font-bold ${colours}`}>{label}</span></span>
      </button>
    </li>
  );
}

export default function AdminDashboard() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState(null);

  useEffect(() => {
    let alive = true;
    const load = () => {
      if (document.hidden) return;
      adminService.getDashboard(...today())
        .then((d) => { if (alive) { setData(d); setError(''); } })
        .catch((e) => { if (alive) setError((e.status && e.message) || 'The server did not answer.'); });
    };
    load();
    const id = setInterval(load, REFRESH_MS);
    document.addEventListener('visibilitychange', load);
    return () => {
      alive = false;
      clearInterval(id);
      document.removeEventListener('visibilitychange', load);
    };
  }, []);

  const running = data?.exams.filter((e) => e.status === 'active').length;

  return (
    <AdminLayout title="Today" subtitle={new Date().toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' })}>
      {error && <p role="alert" className="mb-md p-md rounded-lg bg-error-container text-on-error-container">{data ? `Not up to date since ${clockTime(data.server_time)}. Trying again. ` : ''}{error}</p>}
      {!data ? !error && <p className="py-xl text-center text-on-surface-variant">Loading today...</p> : (
        <div className="space-y-xl">
          {data.waiting.total > 0 && (
            <section className="p-md rounded-xl border-2 border-secondary flex flex-wrap items-center gap-md">
              <div className="min-w-0 flex-1 basis-60">
                <h2 className="text-xl font-bold text-primary">{count(data.waiting.total, 'teacher')} waiting for approval</h2>
                <p className="text-on-surface-variant break-words">{data.waiting.names.join(', ')}{data.waiting.total > data.waiting.names.length && ` and ${data.waiting.total - data.waiting.names.length} more`}</p>
              </div>
              <Link to="/admin/people" className={`${primary} inline-flex items-center`}>Review</Link>
            </section>
          )}

          <dl className="grid grid-cols-3 divide-x divide-outline-variant bg-surface-container-lowest border border-outline-variant rounded-xl">
            {[['Exams running', running], ['Students writing', data.writing], ['Students with alerts', data.students_with_alerts]].map(([label, value]) => (
              <div key={label} className="p-sm sm:p-md flex flex-col-reverse justify-end">
                <dt className="text-sm text-on-surface-variant">{label}</dt>
                <dd className="text-3xl font-extrabold text-primary">{value}</dd>
              </div>
            ))}
          </dl>

          <section>
            <h2 className="text-xl font-bold text-primary mb-sm">Exams today</h2>
            {data.exams.length > 0
              ? <ul className={list}>{data.exams.map((e) => <ExamRow key={e.id} exam={e} onOpen={() => setOpen(e)} />)}</ul>
              : <p className="text-on-surface-variant">No exams today.</p>}
          </section>

          <section>
            <h2 className="text-xl font-bold text-primary">Alerts today</h2>
            <p className="mb-sm text-on-surface-variant">Serious ones only. Those a teacher marked as a false alarm are left out.</p>
            {data.alerts.length > 0 ? (
              <ul className={list}>
                {data.alerts.map((a) => (
                  <li key={`${a.exam_id}-${a.student_id}`} className="p-md grid gap-x-md gap-y-xs md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)_8rem]">
                    <span className="min-w-0 break-words"><span className="block font-bold">{a.student}</span><span className="block text-sm text-on-surface-variant">{a.exam}</span></span>
                    <span className="text-sm">{Object.entries(a.kinds).map(([kind, n]) => `${eventName(kind)}${n > 1 ? ` (${n} times)` : ''}`).join(', ')}</span>
                    <span className="text-sm text-on-surface-variant md:text-right">Last at {clockTime(a.last_at)}</span>
                  </li>
                ))}
              </ul>
            ) : <p className="text-on-surface-variant">None so far.</p>}
            {data.students_with_alerts > data.alerts.length && <p className="mt-sm text-sm text-on-surface-variant">Showing the latest {data.alerts.length}. Open an exam above to see all its students.</p>}
          </section>

          {data.next_exams.length > 0 && (
            <section>
              <h2 className="text-xl font-bold text-primary mb-sm">Coming up</h2>
              <ul className={list}>
                {data.next_exams.map((e) => (
                  <li key={e.id} className="p-md grid gap-x-md md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
                    <span className="min-w-0 break-words"><span className="font-bold">{e.title}</span>, {e.teacher}</span>
                    <span className="text-sm text-on-surface-variant md:text-right">{dayTime(e.start_time)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
      {open && <ExamDialog exam={open} onClose={() => setOpen(null)} />}
    </AdminLayout>
  );
}
