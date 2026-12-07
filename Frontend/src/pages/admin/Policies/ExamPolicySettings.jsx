import { useEffect, useState } from 'react';
import { AdminLayout } from '../../../layouts/AdminLayout.jsx';
import { examService } from '../../../services/examService.js';
import { field, primary } from '../People/people.js';

const SWITCHES = [
  ['camera_required', 'Camera', 'Students must turn on their camera.'],
  ['microphone_required', 'Microphone', 'Students must turn on their microphone.'],
  ['fullscreen_required', 'Fullscreen', 'The exam fills the screen, and leaving it is recorded.'],
];
const NUMBERS = [
  ['tab_switch_limit', 'Tab switch limit', 'The exam is submitted when a student leaves it this many times. 0 means no limit.', 0],
  ['pass_percent', 'Pass mark (%)', 'Used when the teacher does not set a pass mark.', 1],
];

export default function ExamPolicySettings() {
  const [rules, setRules] = useState(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let alive = true;
    examService.getRules()
      .then((d) => { if (alive) setRules(d); })
      .catch((e) => { if (alive) setError((e.status && e.message) || 'The server did not answer.'); });
    return () => { alive = false; };
  }, []);

  function set(name, value) {
    setNotice('');
    setRules((r) => ({ ...r, [name]: value }));
  }

  async function save(e) {
    e.preventDefault();
    setBusy(true);
    setNotice('');
    setError('');
    try {
      setRules(await examService.setRules(rules));
      setNotice('Saved. New exams start with these rules.');
    } catch (err) {
      setError((err.status && err.message) || 'The server did not answer. Try again.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminLayout title="Exam rules" subtitle="What every new exam starts with. Teachers can still change it for one exam. Exams already made stay as they are.">
      {error && <p role="alert" className="mb-md p-md rounded-lg bg-error-container text-on-error-container">{error}</p>}
      {!rules ? !error && <p className="py-xl text-center text-on-surface-variant">Loading rules...</p> : (
        <form onSubmit={save} className="max-w-3xl">
          <div className="bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant">
            {SWITCHES.map(([name, label, note]) => (
              <label key={name} className="p-md flex items-center gap-md cursor-pointer">
                <span className="min-w-0 flex-1"><span className="block font-bold">{label}</span><span id={name} className="block text-sm text-on-surface-variant">{note}</span></span>
                <input type="checkbox" aria-label={label} aria-describedby={name} checked={rules[name]} disabled={busy} onChange={(e) => set(name, e.target.checked)} className="h-5 w-5 shrink-0" />
              </label>
            ))}
            {NUMBERS.map(([name, label, note, min]) => (
              <label key={name} className="p-md flex items-center gap-md">
                <span className="min-w-0 flex-1"><span className="block font-bold">{label}</span><span id={name} className="block text-sm text-on-surface-variant">{note}</span></span>
                <input type="number" aria-label={label} aria-describedby={name} required min={min} max={100} step={1} value={rules[name]} disabled={busy} onChange={(e) => set(name, e.target.value)} className={`${field} w-20 shrink-0`} />
              </label>
            ))}
          </div>
          <div className="mt-md flex flex-wrap items-center gap-md">
            <button type="submit" className={primary} disabled={busy}>{busy ? 'Saving...' : 'Save'}</button>
            <p role="status">{notice}</p>
          </div>
        </form>
      )}
    </AdminLayout>
  );
}
