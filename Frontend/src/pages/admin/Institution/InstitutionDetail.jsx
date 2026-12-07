import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { AdminLayout } from '../../../layouts/AdminLayout.jsx';
import { adminService } from '../../../services/adminService.js';
import { field, primary, secondary } from '../People/people.js';
import FormDialog from './FormDialog.jsx';
import { DEPARTMENT_FIELDS, INSTITUTION_FIELDS, count, matches } from './institution.js';

const link = 'font-bold text-secondary underline';
const list = 'bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant';

function Batches({ place, peopleLink, onRename }) {
  return (
    <section>
      <h2 className="text-xl font-bold text-primary">Batches</h2>
      <p className="mb-sm text-on-surface-variant">A batch appears here when a student has it. Set it in an invite file, or on a student in People.</p>
      {place.batches.length > 0 && (
        <ul className={list}>
          {place.batches.map((b) => (
            <li key={b.name} className="p-md flex flex-wrap items-center gap-md">
              <span className="min-w-0 flex-1 basis-40 font-bold break-words">{b.name}</span>
              <Link to={peopleLink({ batch: b.name, role: 'student' })} className={`text-sm ${link}`}>{count(b.students, 'student')}</Link>
              <button type="button" className={secondary} aria-label={`Rename batch ${b.name}`} onClick={() => onRename(b)}>Rename</button>
            </li>
          ))}
        </ul>
      )}
      {place.without_batch > 0 && (
        <p className="mt-sm"><Link to={peopleLink({ batch: '-', role: 'student' })} className={link}>{count(place.without_batch, 'student')} without a batch</Link></p>
      )}
      {!place.batches.length && !place.without_batch && <p className="text-on-surface-variant">No students yet.</p>}
    </section>
  );
}

export default function InstitutionDetail() {
  const id = Number(useParams().id);
  const [loaded, setLoaded] = useState(null);
  const [version, setVersion] = useState(0);
  const [search, setSearch] = useState('');
  const [form, setForm] = useState(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let alive = true;
    adminService.getInstitution(id)
      .then((d) => { if (alive) setLoaded(d); })
      .catch((e) => { if (alive) setError(e.message || 'Could not load this institution.'); });
    return () => { alive = false; };
  }, [id, version]);

  const place = loaded?.id === id ? loaded : null;
  const changed = (text) => { setError(''); setNotice(text); setVersion((v) => v + 1); };
  const peopleLink = (filters) => `/admin/people?${new URLSearchParams({ institution_id: id, ...filters })}`;

  async function run(call, text) {
    setConfirming(false);
    setBusy(true);
    setNotice('');
    setError('');
    try {
      await call();
      changed(text);
    } catch (e) {
      setError(e.message || 'That did not work. Try again.');
    } finally {
      setBusy(false);
    }
  }

  const switchDepartment = (d) => run(
    () => adminService.updateDepartment(d.id, { is_active: !d.is_active }),
    d.is_active ? `${d.name} is deactivated. It can no longer be chosen, and its people stay in it.` : `${d.name} can be chosen again.`,
  );

  const renameBatch = (b) => setForm({
    title: `Rename batch ${b.name}`, yes: 'Rename', start: { name: b.name },
    note: `This changes it for ${count(b.students, 'student')}. If you enter the name of another batch, the two become one and cannot be separated again.`,
    fields: [{ name: 'name', label: 'New name', required: true, max: 255 }],
    save: async ({ name }) => {
      if (name === b.name) return;
      const r = await adminService.renameBatch(id, b.name, name);
      changed(`${count(r.students, 'student')} moved from batch ${b.name} to ${name}.`);
    },
  });

  const departments = place?.departments.filter((d) => matches(d, search)) || [];

  return (
    <AdminLayout>
      <Link to="/admin/institution" className={link}>All institutions</Link>
      {/* Sticky, because the departments are a long way down. */}
      <div role="status" className="sticky top-20 z-10">{notice && <p className="mt-md p-md rounded-lg bg-tertiary-fixed text-on-tertiary-fixed">{notice}</p>}</div>
      {error && <p role="alert" className="sticky top-20 z-10 mt-md p-md rounded-lg bg-error-container text-on-error-container">{error}</p>}
      {!place ? !error && <p className="py-xl text-center text-on-surface-variant">Loading...</p> : (
        <div className="mt-md space-y-xl max-w-5xl">
          <section>
            <div className="flex flex-wrap items-start gap-md">
              <div className="min-w-0 flex-1 basis-80">
                <h1 className="text-3xl font-extrabold leading-tight text-primary break-words">{place.name}</h1>
                <p className="mt-xs text-on-surface-variant break-words">{[place.code, place.address, place.city, place.state, place.country].filter(Boolean).join(', ')}</p>
                <p className="mt-sm flex flex-wrap gap-md">
                  <Link to={peopleLink({ role: 'student' })} className={link}>{count(place.students, 'student')}</Link>
                  <Link to={peopleLink({ role: 'teacher' })} className={link}>{count(place.teachers, 'teacher')}</Link>
                </p>
              </div>
              <div className="flex gap-sm">
                <button
                  type="button" className={secondary} disabled={busy}
                  onClick={() => setForm({
                    title: 'Edit institution', fields: INSTITUTION_FIELDS, start: place,
                    save: async (values) => { await adminService.updateInstitution(id, values); changed('Saved.'); },
                  })}
                >
                  Edit
                </button>
                {place.is_active && <button type="button" className={secondary} disabled={busy} onClick={() => setConfirming(true)}>Deactivate</button>}
              </div>
            </div>
            {confirming && (
              <div role="alertdialog" aria-label="Please confirm" aria-describedby="deactivate-question" className="mt-md p-md rounded-lg border-2 border-secondary">
                <p id="deactivate-question" className="mb-sm">Deactivate {place.name}? Nobody new can choose it or be invited to it. The people already there can still sign in and take exams.</p>
                <div className="flex flex-wrap gap-sm">
                  <button type="button" autoFocus className={primary} onClick={() => run(() => adminService.updateInstitution(id, { is_active: false }), `${place.name} is deactivated.`)}>Deactivate</button>
                  <button type="button" className={secondary} onClick={() => setConfirming(false)}>Cancel</button>
                </div>
              </div>
            )}
            {!place.is_active && (
              <div className="mt-md p-md rounded-lg bg-error-container text-on-error-container flex flex-wrap items-center gap-md">
                <p className="flex-1 basis-60">Deactivated. Nobody new can choose it or be invited to it.</p>
                <button type="button" className={primary} disabled={busy} onClick={() => run(() => adminService.updateInstitution(id, { is_active: true }), `${place.name} can be chosen again.`)}>Activate</button>
              </div>
            )}
          </section>

          <Batches place={place} peopleLink={peopleLink} onRename={renameBatch} />

          <section>
            <h2 className="text-xl font-bold text-primary">Departments</h2>
            <div className="my-sm flex flex-wrap gap-sm">
              <input type="search" aria-label="Search departments" placeholder="Name or code" maxLength={100} value={search} onChange={(e) => setSearch(e.target.value)} className={`${field} flex-1 basis-64`} />
              <button
                type="button" className={primary}
                onClick={() => setForm({
                  title: 'Add a department', yes: 'Add', fields: DEPARTMENT_FIELDS,
                  save: async (values) => { await adminService.createDepartment({ ...values, institution_id: id }); setSearch(''); changed(`${values.name} is added.`); },
                })}
              >
                Add a department
              </button>
            </div>
            <p role="status" className="mb-sm text-sm text-on-surface-variant">{count(departments.length, 'department')}{search && ' found'}</p>
            {departments.length > 0 && (
              <ul className={list}>
                {departments.map((d) => (
                  <li key={d.id} className="p-md flex flex-wrap items-center gap-md">
                    <div className="min-w-0 flex-1 basis-60">
                      <p className="font-bold break-words">{d.name}{!d.is_active && <span className="ml-sm inline-block px-sm rounded-full text-sm bg-error-container text-on-error-container">Deactivated</span>}</p>
                      <p className="text-sm text-on-surface-variant break-words">{d.code}</p>
                    </div>
                    {d.students + d.teachers > 0 && <Link to={peopleLink({ department_id: d.id })} className={`text-sm ${link}`}>{count(d.students, 'student')}, {count(d.teachers, 'teacher')}</Link>}
                    <div className="flex gap-sm">
                      <button
                        type="button" className={secondary} disabled={busy} aria-label={`Edit ${d.name}`}
                        onClick={() => setForm({
                          title: 'Edit department', fields: DEPARTMENT_FIELDS, start: d,
                          save: async (values) => { await adminService.updateDepartment(d.id, values); changed(`${values.name} is saved.`); },
                        })}
                      >
                        Edit
                      </button>
                      <button type="button" className={secondary} disabled={busy} aria-label={`${d.is_active ? 'Deactivate' : 'Activate'} ${d.name}`} onClick={() => switchDepartment(d)}>{d.is_active ? 'Deactivate' : 'Activate'}</button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
      {form && <FormDialog {...form} onClose={() => setForm(null)} />}
    </AdminLayout>
  );
}
