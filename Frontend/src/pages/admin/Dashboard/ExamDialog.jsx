import { useEffect, useRef, useState } from 'react';
import { Icon } from '../../../layouts/AdminLayout.jsx';
import { teacherProctorService } from '../../../services/teacherProctorService.js';
import { clockTime } from '../../../utils/examTiming.js';
import { count } from '../Institution/institution.js';

const REFRESH_MS = 15000;

function state(s) {
  if (s.state === 'writing') return `Writing, ${s.answered} of ${s.total_questions} answered, ${Math.ceil(s.time_left_seconds / 60)} min left`;
  if (s.state === 'submitted') return s.submitted_at ? `Submitted at ${clockTime(s.submitted_at)}` : 'Submitted';
  return s.state === 'absent' ? 'Absent' : 'Not started';
}

// The students of one exam, to look at. Running the exam stays with its teacher.
export default function ExamDialog({ exam, onClose }) {
  const dialog = useRef(null);
  const [room, setRoom] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => { dialog.current?.showModal(); }, []);

  useEffect(() => {
    let alive = true;
    const load = () => teacherProctorService.getLiveRoom(exam.id)
      .then((d) => { if (alive) { setRoom(d); setError(''); } })
      .catch((e) => { if (alive) setError(e.message || 'Could not load the students.'); });
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => { alive = false; clearInterval(id); };
  }, [exam.id]);

  return (
    <dialog
      ref={dialog} aria-labelledby="exam-title" onClose={onClose}
      onClick={(e) => { if (e.target === dialog.current) dialog.current.close(); }}
      className="m-auto w-[min(42rem,calc(100vw-1.5rem))] max-h-[calc(100dvh-1.5rem)] rounded-xl bg-surface-container-lowest text-on-surface backdrop:bg-black/50"
    >
      <div className="p-md sm:p-lg space-y-md">
        <div className="flex items-start gap-sm">
          <div className="min-w-0 flex-1">
            <h2 id="exam-title" className="text-xl font-bold text-primary break-words">{exam.title}</h2>
            <p className="text-on-surface-variant break-words">Teacher: {exam.teacher}, <a href={`mailto:${exam.teacher_email}`} className="font-bold text-secondary underline">{exam.teacher_email}</a></p>
          </div>
          <button type="button" aria-label="Close" onClick={() => dialog.current.close()} className="-mr-sm -mt-sm flex h-11 w-11 shrink-0 items-center justify-center rounded-lg hover:bg-surface-container-low">
            <Icon name="close" />
          </button>
        </div>
        {error && <p role="alert" className="p-sm rounded-lg bg-error-container text-on-error-container">{error}</p>}
        {!room ? !error && <p className="text-on-surface-variant">Loading students...</p> : (
          <>
            <h3 className="font-bold text-primary">{count(room.students.length, 'student')}</h3>
            {room.students.length === 0 ? <p className="text-on-surface-variant">The teacher has not assigned anyone yet.</p> : (
              <ul className="divide-y divide-outline-variant border-y border-outline-variant">
                {room.students.map((s) => (
                  <li key={s.student_id} className="py-sm grid gap-x-md sm:grid-cols-2">
                    <span className="min-w-0 break-words"><span className="block font-bold">{s.name}</span><span className="block text-sm text-on-surface-variant">{s.email}</span></span>
                    <span className="text-sm">{state(s)}{s.open_alerts > 0 && <span className="block font-bold text-error">{count(s.open_alerts, 'alert')}</span>}</span>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </dialog>
  );
}
