import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { AdminLayout } from '../../../layouts/AdminLayout.jsx';
import { adminService } from '../../../services/adminService.js';
import { field, primary } from '../People/people.js';
import FormDialog from './FormDialog.jsx';
import { INSTITUTION_FIELDS, count, matches } from './institution.js';

export default function Institutions() {
  const navigate = useNavigate();
  // The search lives in the address, so Back from an institution keeps it.
  const [params, setParams] = useSearchParams();
  const search = params.get('q') || '';
  const status = params.get('status') || '';
  const [list, setList] = useState(null);
  const [error, setError] = useState('');
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    let alive = true;
    adminService.getInstitutions().then((d) => { if (alive) setList(d); }).catch((e) => { if (alive) setError(e.message || 'Could not load the institutions.'); });
    return () => { alive = false; };
  }, []);

  function setParam(key, value) {
    setParams((old) => {
      const next = new URLSearchParams(old);
      if (value) next.set(key, value); else next.delete(key);
      return next;
    }, { replace: true });
  }

  const shown = (list || []).filter((i) => matches(i, search) && (!status || i.is_active === (status === 'active')));
  // Those with people first, because most of a long list is usually empty.
  const groups = [
    ['With people', shown.filter((i) => i.students + i.teachers > 0)],
    ['Nobody yet', shown.filter((i) => i.students + i.teachers === 0)],
  ].filter(([, rows]) => rows.length);

  return (
    <AdminLayout title="Institutions" subtitle="The colleges and schools people belong to, with their departments and batches.">
      {error && <p role="alert" className="mb-md p-md rounded-lg bg-error-container text-on-error-container">{error}</p>}
      <div className="flex flex-wrap gap-sm mb-md">
        <input type="search" aria-label="Search institutions" placeholder="Name, code or city" maxLength={100} value={search} onChange={(e) => setParam('q', e.target.value)} className={`${field} flex-1 basis-64`} />
        <select aria-label="Status" value={status} onChange={(e) => setParam('status', e.target.value)} className={field}>
          <option value="">Any status</option>
          <option value="active">Active</option>
          <option value="deactivated">Deactivated</option>
        </select>
        <button type="button" className={primary} onClick={() => setAdding(true)}>Add an institution</button>
      </div>

      {!list ? !error && <p className="py-xl text-center text-on-surface-variant">Loading institutions...</p> : (
        <>
          <p role="status" className="mb-sm text-sm text-on-surface-variant">{count(shown.length, 'institution')}{(search || status) && ' found'}</p>
          {!shown.length && <p className="py-xl text-center text-on-surface-variant">{list.length ? 'None match. Try fewer words.' : 'There are none yet. Add the first one.'}</p>}
          {groups.map(([title, rows]) => (
            <section key={title} className="mb-lg">
              <h2 className="text-xl font-bold text-primary mb-sm">{title}</h2>
              <ul className="bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant overflow-hidden">
                {rows.map((i) => (
                  <li key={i.id}>
                    <Link to={`/admin/institution/${i.id}`} className="p-md grid gap-x-md gap-y-xs items-center md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)_8rem] hover:bg-surface-container-low focus-visible:outline-offset-[-2px]">
                      <span className="min-w-0">
                        <span className="block font-bold break-words">{i.name}</span>
                        <span className="block text-sm text-on-surface-variant break-words">{[i.code, i.city].filter(Boolean).join(', ')}</span>
                      </span>
                      <span className="text-sm text-on-surface-variant">
                        {i.students + i.teachers > 0 && `${count(i.students, 'student')}, ${count(i.teachers, 'teacher')}, `}{count(i.departments, 'department')}
                      </span>
                      <span className="md:text-right">{!i.is_active && <span className="inline-block px-sm py-xs rounded-full text-sm font-bold bg-error-container text-on-error-container">Deactivated</span>}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </>
      )}

      {adding && (
        <FormDialog
          title="Add an institution" yes="Add" fields={INSTITUTION_FIELDS} onClose={() => setAdding(false)}
          save={async (values) => { const made = await adminService.createInstitution(values); navigate(`/admin/institution/${made.id}`); }}
        />
      )}
    </AdminLayout>
  );
}
