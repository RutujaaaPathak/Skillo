import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AdminLayout } from '../../../layouts/AdminLayout.jsx';
import { useAuth } from '../../../context/AuthContext.jsx';
import { adminService } from '../../../services/adminService.js';
import { authService } from '../../../services/authService.js';
import Pages from '../Pages.jsx';
import { InstitutionSelect } from './InstitutionSelect.jsx';
import PersonDialog from './PersonDialog.jsx';
import { field, personStatus, primary, secondary, when } from './people.js';

const PAGE = 25;
const FILTERS = ['q', 'role', 'status', 'institution_id', 'department_id', 'batch'];

function WaitingTeacher({ teacher, institutions, busy, onApprove, onDecline }) {
  const [institution, setInstitution] = useState(teacher.institution_id ?? '');
  const needsInstitution = institutions.length > 0 && !institution;
  return (
    <li className="p-md flex flex-wrap items-center gap-md">
      <div className="min-w-0 flex-1 basis-60">
        <p className="font-bold break-words">{teacher.name}</p>
        <p className="text-sm text-on-surface-variant break-words">{teacher.email}</p>
        <p className="text-sm text-on-surface-variant">Signed up {when(teacher.created_at)}</p>
      </div>
      <div className="basis-64">
        <InstitutionSelect institutions={institutions} value={institution} disabled={busy} aria-label={`Institution for ${teacher.name}`} onChange={(e) => setInstitution(e.target.value)} />
        {needsInstitution && <p className="mt-xs text-sm text-on-surface-variant">Choose an institution to approve.</p>}
      </div>
      <div className="flex gap-sm">
        <button type="button" className={primary} disabled={busy || needsInstitution} aria-label={`Approve ${teacher.name}`} onClick={() => onApprove(Number(institution) || null)}>Approve</button>
        <button type="button" className={secondary} disabled={busy} aria-label={`Decline ${teacher.name}`} onClick={onDecline}>Decline</button>
      </div>
    </li>
  );
}

export default function People() {
  const { user: me } = useAuth();
  // The filters live in the address, so Back and a reload keep them.
  const [params, setParams] = useSearchParams();
  const filters = Object.fromEntries(FILTERS.map((k) => [k, params.get(k) || '']));
  const page = Math.max(1, Math.floor(Number(params.get('page'))) || 1);
  const [search, setSearch] = useState(filters.q);
  const typing = useRef(null);

  const [list, setList] = useState(null);
  const [waiting, setWaiting] = useState({ total: 0, users: [] });
  const [institutions, setInstitutions] = useState([]);
  const [place, setPlace] = useState(null); // the chosen institution's departments and batches
  const [version, setVersion] = useState(0); // goes up when someone changed
  const [open, setOpen] = useState(null);
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const query = JSON.stringify({ ...filters, skip: (page - 1) * PAGE, limit: PAGE });
  useEffect(() => {
    let alive = true;
    authService.adminListUsers(JSON.parse(query))
      .then((data) => { if (alive) { setList(data); setError(''); } })
      .catch((e) => { if (alive) setError(e.message || 'Could not load people.'); });
    return () => { alive = false; };
  }, [query, version]);

  useEffect(() => {
    let alive = true;
    authService.adminListUsers({ status: 'waiting', limit: 100 }).then((data) => { if (alive) setWaiting(data); }).catch(() => {});
    return () => { alive = false; };
  }, [version]);

  useEffect(() => {
    let alive = true;
    authService.getInstitutions().then((data) => { if (alive) setInstitutions(data); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  const chosen = Number(filters.institution_id) || null;
  useEffect(() => {
    if (!chosen) return undefined;
    let alive = true;
    adminService.getInstitution(chosen).then((data) => { if (alive) setPlace(data); }).catch(() => {});
    return () => { alive = false; };
  }, [chosen, version]);
  const inside = place?.id === chosen ? place : null;

  useEffect(() => () => clearTimeout(typing.current), []);

  function setParam(changes) {
    setParams((old) => {
      const next = new URLSearchParams(old);
      if (!('page' in changes)) next.delete('page');
      Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
      return next;
    }, { replace: !('page' in changes) });
  }

  function type(value) {
    setSearch(value);
    clearTimeout(typing.current);
    typing.current = setTimeout(() => setParam({ q: value.trim() }), 300);
  }

  function clear() {
    clearTimeout(typing.current);
    setSearch('');
    setParams({}, { replace: true });
  }

  async function decide(t, data, done) {
    setBusyId(t.id);
    setError('');
    setNotice('');
    try {
      await authService.adminUpdateUser(t.id, data);
      setNotice(done);
      setVersion((v) => v + 1);
    } catch (e) {
      setError(e.message || 'That did not work. Try again.');
    } finally {
      setBusyId(null);
    }
  }

  const filtered = FILTERS.some((k) => filters[k]);

  return (
    <AdminLayout title="People" subtitle="Find students, teachers and admins, and manage their access.">
      <div role="status">{notice && <p className="mb-md p-md rounded-lg bg-tertiary-fixed text-on-tertiary-fixed">{notice}</p>}</div>
      {error && <p role="alert" className="mb-md p-md rounded-lg bg-error-container text-on-error-container">{error}</p>}

      {waiting.total > 0 && (
        <section className="mb-lg">
          <h2 className="text-xl font-bold text-primary mb-sm">Teachers waiting for approval ({waiting.total})</h2>
          <ul className="bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant">
            {waiting.users.map((t) => (
              <WaitingTeacher
                key={t.id} teacher={t} institutions={institutions} busy={busyId === t.id}
                onApprove={(institution_id) => decide(t, { is_approved: true, institution_id }, `${t.name} is approved and can use Skillo now.`)}
                onDecline={() => decide(t, { is_active: false }, `${t.name} was declined and cannot sign in. To undo this, find them below and activate the account.`)}
              />
            ))}
          </ul>
        </section>
      )}

      <section aria-label="Everyone">
        <div className="flex flex-wrap gap-sm mb-md">
          <input
            type="search" aria-label="Search people" placeholder="Name, email, ID or roll number" maxLength={100}
            value={search} onChange={(e) => type(e.target.value)} className={`${field} flex-1 basis-64`}
          />
          <select aria-label="Role" value={filters.role} onChange={(e) => setParam({ role: e.target.value })} className={field}>
            <option value="">All roles</option>
            <option value="student">Students</option>
            <option value="teacher">Teachers</option>
            <option value="admin">Admins</option>
          </select>
          <select aria-label="Status" value={filters.status} onChange={(e) => setParam({ status: e.target.value })} className={field}>
            <option value="">Any status</option>
            <option value="active">Active</option>
            <option value="waiting">Waiting for approval</option>
            <option value="unconfirmed">Email not confirmed</option>
            <option value="deactivated">Deactivated</option>
          </select>
          <select aria-label="Institution" value={filters.institution_id} onChange={(e) => setParam({ institution_id: e.target.value, department_id: '', batch: '' })} className={`${field} w-full sm:w-64`}>
            <option value="">All institutions</option>
            <option value="0">No institution</option>
            {institutions.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
          </select>
          {inside && (
            <>
              <select aria-label="Department" value={filters.department_id} onChange={(e) => setParam({ department_id: e.target.value })} className={`${field} w-full sm:w-56`}>
                <option value="">All departments</option>
                <option value="0">No department</option>
                {inside.departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
              <select aria-label="Batch" value={filters.batch} onChange={(e) => setParam({ batch: e.target.value })} className={field}>
                <option value="">All batches</option>
                <option value="-">No batch</option>
                {inside.batches.map((b) => <option key={b.name} value={b.name}>{b.name}</option>)}
              </select>
            </>
          )}
          {filtered && <button type="button" className={secondary} onClick={clear}>Clear</button>}
        </div>

        {!list ? !error && <p className="py-xl text-center text-on-surface-variant">Loading people...</p> : (
          <>
            <p role="status" className="mb-sm text-sm text-on-surface-variant">{list.total} {list.total === 1 ? 'person' : 'people'}{filtered && ' found'}</p>
            {list.users.length === 0 ? (
              <p className="py-xl text-center text-on-surface-variant">{list.total ? 'This page is empty. Go back a page.' : 'Nobody matches. Try fewer words or clear the filters.'}</p>
            ) : (
              <ul className="bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant overflow-hidden">
                {list.users.map((u) => {
                  const [label, colours] = personStatus(u);
                  return (
                    <li key={u.id}>
                      <button type="button" onClick={() => setOpen(u)} className="w-full p-md text-left grid gap-x-md gap-y-xs items-center md:grid-cols-[minmax(0,2fr)_5rem_minmax(0,2fr)_11rem] hover:bg-surface-container-low focus-visible:outline-offset-[-2px]">
                        <span className="min-w-0">
                          <span className="block font-bold break-words">{u.name}{u.id === me?.id && ' (you)'}</span>
                          <span className="block text-sm text-on-surface-variant break-words">{u.email}</span>
                        </span>
                        <span className="text-sm capitalize">{u.role}</span>
                        <span className="text-sm text-on-surface-variant break-words">{[u.college, u.role === 'student' && u.roll_number && `Roll ${u.roll_number}`].filter(Boolean).join(', ')}</span>
                        <span className="md:text-right"><span className={`inline-block px-sm py-xs rounded-full text-sm font-bold ${colours}`}>{label}</span></span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            <Pages page={page} total={list.total} size={PAGE} onPage={(p) => setParam({ page: String(p) })} />
          </>
        )}
      </section>

      {open && (
        <PersonDialog
          key={open.id} person={open} self={open.id === me?.id} institutions={institutions}
          onChanged={(u) => { setOpen(u); setNotice(''); setVersion((v) => v + 1); }} onClose={() => setOpen(null)}
        />
      )}
    </AdminLayout>
  );
}
