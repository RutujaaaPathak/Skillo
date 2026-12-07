import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../../../layouts/AdminLayout.jsx';
import { adminService } from '../../../services/adminService.js';
import { authService } from '../../../services/authService.js';
import { InstitutionSelect } from './InstitutionSelect.jsx';
import { field, personStatus, primary, secondary, when } from './people.js';

const a = (role) => (role === 'admin' ? 'an admin' : `a ${role}`);

const ROLE_NOTE = {
  teacher: 'They will see the students of their institution.',
  student: 'They will only have the student pages.',
  admin: 'They will have the same control as you, over everyone.',
};

function Detail({ label, children }) {
  return (
    <div>
      <dt className="text-sm text-on-surface-variant">{label}</dt>
      <dd className="break-words">{children || 'Not given'}</dd>
    </div>
  );
}

function ResetLink({ person, ask, busy, run }) {
  const [link, setLink] = useState(null);
  const [copied, setCopied] = useState(false);
  const make = (byEmail) => run(
    () => authService.adminResetLink(person.id, byEmail),
    (r) => { setCopied(false); setLink(r.link); return byEmail ? `A reset link was emailed to ${person.email}. It works for ${r.hours} hours.` : ''; },
  );
  return (
    <section className="border-t border-outline-variant pt-md">
      <h3 className="font-bold text-primary">Password</h3>
      <p className="text-sm text-on-surface-variant mb-sm">They choose the new password themselves. Their current one keeps working until then.</p>
      <div className="flex flex-wrap gap-sm">
        <button type="button" className={secondary} disabled={busy} onClick={() => make(true)}>Email a reset link</button>
        {person.role !== 'admin' && (
          <button
            type="button" className={secondary} disabled={busy}
            onClick={() => ask({ text: `Make a link to pass on yourself? Anyone who has it can set ${person.name}'s password, so give it only to them.`, yes: 'Make the link', run: () => make(false) })}
          >
            Make a link to copy
          </button>
        )}
      </div>
      {link && (
        <div className="mt-sm">
          <label className="text-sm font-bold" htmlFor="reset-link">Reset link, works once within 24 hours</label>
          <div className="mt-xs flex gap-sm">
            <input id="reset-link" readOnly value={link} onFocus={(e) => e.target.select()} className={`${field} min-w-0 flex-1`} />
            <button type="button" className={primary} onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true), () => document.getElementById('reset-link')?.select())}>
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function Belongs({ person, busy, change }) {
  const [place, setPlace] = useState(null);
  const [batch, setBatch] = useState(person.batch || '');
  useEffect(() => {
    let alive = true;
    adminService.getInstitution(person.institution_id).then((d) => { if (alive) setPlace(d); }).catch(() => {});
    return () => { alive = false; };
  }, [person.institution_id]);
  const typed = batch.trim();
  return (
    <>
      <label className="block">
        <span className="block font-bold text-primary mb-xs">Department</span>
        <select
          value={person.department_id ?? ''} disabled={busy || !place} className={`${field} w-full`}
          onChange={(e) => change({ department_id: Number(e.target.value) || null }, `${person.name}'s department is saved.`)}
        >
          <option value="">No department</option>
          {place?.departments.filter((d) => d.is_active || d.id === person.department_id).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
      </label>
      {person.role === 'student' && (
        <form onSubmit={(e) => { e.preventDefault(); change({ batch: typed || null }, `${person.name}'s batch is saved.`); }}>
          <label className="block font-bold text-primary mb-xs" htmlFor="person-batch">Batch</label>
          <div className="flex gap-sm">
            <input id="person-batch" list="person-batches" autoComplete="off" maxLength={255} placeholder="2024-2028" value={batch} disabled={busy} onChange={(e) => setBatch(e.target.value)} className={`${field} min-w-0 flex-1`} />
            <datalist id="person-batches">{place?.batches.map((b) => <option key={b.name} value={b.name} />)}</datalist>
            <button type="submit" className={secondary} disabled={busy || typed === (person.batch || '')}>Save</button>
          </div>
        </form>
      )}
    </>
  );
}

// `onChanged` gets the person as the server now has them.
export default function PersonDialog({ person, self, institutions, onChanged, onClose }) {
  const dialog = useRef(null);
  const [question, setQuestion] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);

  useEffect(() => { dialog.current?.showModal(); }, []);

  async function run(call, done) {
    setQuestion(null);
    setBusy(true);
    setMessage(null);
    try {
      const text = done(await call());
      if (text) setMessage({ text });
    } catch (e) {
      setMessage({ text: e.message || 'That did not work. Try again.', bad: true });
    } finally {
      setBusy(false);
    }
  }

  const change = (data, text) => run(
    () => authService.adminUpdateUser(person.id, data),
    (r) => { onChanged(r.user); return text; },
  );
  const ask = (q) => { setMessage(null); setQuestion(q); };
  const askChange = (text, yes, data, done) => ask({ text, yes, run: () => change(data, done) });

  const placeName = (id) => institutions.find((i) => i.id === Number(id))?.name || 'no institution';
  const [label, colours] = personStatus(person);

  return (
    <dialog
      ref={dialog} aria-labelledby="person-name" onClose={onClose}
      onClick={(e) => { if (e.target === dialog.current) dialog.current.close(); }}
      className="m-auto w-[min(42rem,calc(100vw-1.5rem))] max-h-[calc(100dvh-1.5rem)] rounded-xl bg-surface-container-lowest text-on-surface backdrop:bg-black/50"
    >
      <div className="p-md sm:p-lg space-y-md">
        <div className="flex items-start gap-sm">
          <div className="min-w-0 flex-1">
            <h2 id="person-name" className="text-xl font-bold text-primary break-words">{person.name}{self && ' (you)'}</h2>
            <p className="text-on-surface-variant break-words">{person.email}</p>
            <span className={`mt-xs inline-block px-sm py-xs rounded-full text-sm font-bold ${colours}`}>{label}</span>
          </div>
          <button type="button" aria-label="Close" onClick={() => dialog.current.close()} className="-mr-sm -mt-sm flex h-11 w-11 shrink-0 items-center justify-center rounded-lg hover:bg-surface-container-low">
            <Icon name="close" />
          </button>
        </div>

        <div role="status" className="sticky top-0 z-10">
          {message && <p className={`p-sm rounded-lg ${message.bad ? 'bg-error-container text-on-error-container' : 'bg-tertiary-fixed text-on-tertiary-fixed'}`}>{message.text}</p>}
        </div>
        {question && (
          <div role="alertdialog" aria-label="Please confirm" aria-describedby="person-question" className="p-md rounded-lg border-2 border-secondary">
            <p id="person-question" className="mb-sm">{question.text}</p>
            <div className="flex flex-wrap gap-sm">
              <button type="button" autoFocus className={primary} onClick={question.run}>{question.yes}</button>
              <button type="button" className={secondary} onClick={() => setQuestion(null)}>Cancel</button>
            </div>
          </div>
        )}

        <dl className="grid grid-cols-1 sm:grid-cols-2 gap-sm">
          <Detail label={person.role === 'student' ? 'Student ID' : 'Staff ID'}>{person.username}</Detail>
          <Detail label="Phone">{person.phone}</Detail>
          {!person.institution_id && <Detail label="Department">{person.branch}</Detail>}
          {person.role === 'student' && (
            <>
              <Detail label="Roll number">{person.roll_number}</Detail>
              {!person.institution_id && <Detail label="Batch">{person.batch}</Detail>}
              <Detail label="Year and division">{[person.year, person.division].filter(Boolean).join(', ')}</Detail>
            </>
          )}
          <Detail label="Signed up">{when(person.created_at)}</Detail>
          <Detail label="Last sign-in">{when(person.last_login)}</Detail>
        </dl>
        <Link to={`/admin/activity?user_id=${person.id}`} state={{ name: person.name }} className="inline-block font-bold text-secondary underline">See their activity</Link>

        <section className="border-t border-outline-variant pt-md grid grid-cols-1 sm:grid-cols-2 gap-md">
          <label className="block">
            <span className="block font-bold text-primary mb-xs">Role</span>
            <select
              value={person.role} disabled={busy || self} className={`${field} w-full`}
              onChange={(e) => {
                const role = e.target.value;
                const lost = person.role === 'teacher' ? ' Exams they made stay, but nobody else can manage them.' : '';
                askChange(`Make ${person.name} ${a(role)}? ${ROLE_NOTE[role]}${lost}`, `Make ${a(role)}`, { role }, `${person.name} is now ${a(role)}.`);
              }}
            >
              <option value="student">Student</option>
              <option value="teacher">Teacher</option>
              <option value="admin">Admin</option>
            </select>
            {self && <span className="text-sm text-on-surface-variant">You cannot change your own role.</span>}
          </label>
          {person.role !== 'admin' && (
            <label className="block">
              <span className="block font-bold text-primary mb-xs">Institution</span>
              <InstitutionSelect
                institutions={institutions} value={person.institution_id} disabled={busy}
                onChange={(e) => {
                  const id = Number(e.target.value) || null;
                  const effect = person.role === 'teacher' ? 'They will see the students there instead.' : 'Teachers there will be able to assign exams to them.';
                  askChange(`Move ${person.name} to ${placeName(id)}? ${id ? `${effect} ` : ''}Their department is cleared.`, 'Move', { institution_id: id }, `${person.name} now belongs to ${placeName(id)}.`);
                }}
              />
            </label>
          )}
          {person.role !== 'admin' && person.institution_id && <Belongs key={person.institution_id} person={person} busy={busy} change={change} />}
        </section>

        {person.is_active && <ResetLink person={person} ask={ask} busy={busy} run={run} />}

        {person.is_active && !person.is_verified && (
          <section className="border-t border-outline-variant pt-md">
            <h3 className="font-bold text-primary">Email not confirmed</h3>
            <p className="text-sm text-on-surface-variant mb-sm">They cannot use Skillo until they enter the code we emailed. If it does not arrive and you know this is their address, confirm it for them.</p>
            <button type="button" className={secondary} disabled={busy} onClick={() => change({ is_verified: true }, `${person.name}'s email is confirmed.`)}>Confirm their email</button>
          </section>
        )}

        {!self && (
          <section className="border-t border-outline-variant pt-md">
            <h3 className="font-bold text-primary">Access</h3>
            <p className="text-sm text-on-surface-variant mb-sm">{person.is_active ? 'Deactivating signs them out and stops them signing in. Nothing is deleted.' : 'They cannot sign in. Their exams and results are kept.'}</p>
            {person.is_active ? (
              <button type="button" className={secondary} disabled={busy} onClick={() => askChange(`Deactivate ${person.name}? If they are in an exam now, they are stopped.`, 'Deactivate', { is_active: false }, `${person.name} is deactivated and cannot sign in.`)}>Deactivate</button>
            ) : (
              <button type="button" className={primary} disabled={busy} onClick={() => change({ is_active: true }, `${person.name} can sign in again.`)}>Activate</button>
            )}
          </section>
        )}
      </div>
    </dialog>
  );
}
