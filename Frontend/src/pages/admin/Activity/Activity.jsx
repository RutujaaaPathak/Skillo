import { useEffect, useRef, useState } from 'react';
import { useLocation, useSearchParams } from 'react-router-dom';
import { AdminLayout } from '../../../layouts/AdminLayout.jsx';
import { adminService } from '../../../services/adminService.js';
import { dayTime } from '../../../utils/examTiming.js';
import Pages from '../Pages.jsx';
import { field, secondary, when } from '../People/people.js';

const PAGE = 25;
const FILTERS = ['q', 'group', 'from', 'to', 'user_id'];
const GROUPS = [['signins', 'Sign-ins'], ['accounts', 'Accounts'], ['exams', 'Exams'], ['institutions', 'Institutions'], ['announcements', 'Announcements']];

// Midnight where the admin is, `add` days after the given one.
function midnight(day, add = 0) {
  const d = new Date(`${day}T00:00`);
  if (Number.isNaN(d.getTime())) return '';
  d.setDate(d.getDate() + add);
  return d.toISOString();
}

export default function Activity() {
  // The filters live in the address, so Back and a reload keep them.
  const [params, setParams] = useSearchParams();
  const person = useLocation().state?.name;
  const filters = Object.fromEntries(FILTERS.map((k) => [k, params.get(k) || '']));
  const page = Math.max(1, Math.floor(Number(params.get('page'))) || 1);
  const [search, setSearch] = useState(filters.q);
  const typing = useRef(null);
  const [list, setList] = useState(null);
  const [error, setError] = useState('');

  const { from, to, ...rest } = filters;
  const query = JSON.stringify({ ...rest, start: from && midnight(from), end: to && midnight(to, 1), skip: (page - 1) * PAGE, limit: PAGE });
  useEffect(() => {
    let alive = true;
    adminService.getActivity(JSON.parse(query))
      .then((d) => { if (alive) { setList(d); setError(''); } })
      .catch((e) => { if (alive) setError((e.status && e.message) || 'The server did not answer.'); });
    return () => { alive = false; };
  }, [query]);

  useEffect(() => () => clearTimeout(typing.current), []);

  function setParam(changes) {
    setParams((old) => {
      const next = new URLSearchParams(old);
      if (!('page' in changes)) next.delete('page');
      Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
      return next;
    }, { replace: !('page' in changes), state: { name: person } });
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

  const filtered = FILTERS.some((k) => filters[k]);

  return (
    <AdminLayout title="Activity" subtitle="Who did what, and when. Nothing here can be changed or deleted.">
      {error && <p role="alert" className="mb-md p-md rounded-lg bg-error-container text-on-error-container">{error}</p>}
      <div className="flex flex-wrap items-end gap-sm mb-md">
        <input
          type="search" aria-label="Search activity" placeholder="Name, email or exam" maxLength={100}
          value={search} onChange={(e) => type(e.target.value)} className={`${field} flex-1 basis-64`}
        />
        <select aria-label="Kind" value={filters.group} onChange={(e) => setParam({ group: e.target.value })} className={field}>
          <option value="">Everything</option>
          {GROUPS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <label className="text-sm">From <input type="date" value={from} max={to || undefined} onChange={(e) => setParam({ from: e.target.value })} className={field} /></label>
        <label className="text-sm">to <input type="date" value={to} min={from || undefined} onChange={(e) => setParam({ to: e.target.value })} className={field} /></label>
        {filtered && <button type="button" className={secondary} onClick={clear}>Clear</button>}
      </div>
      {filters.user_id && <p className="mb-md">Only what {person || 'one person'} did, and what admins did to their account.</p>}

      {!list ? !error && <p className="py-xl text-center text-on-surface-variant">Loading activity...</p> : (
        <>
          <p role="status" className="mb-sm text-sm text-on-surface-variant">{list.total} {list.total === 1 ? 'entry' : 'entries'}{filtered && ' found'}</p>
          {list.entries.length === 0 ? (
            <p className="py-xl text-center text-on-surface-variant">{list.total ? 'This page is empty. Go back a page.' : filtered ? 'Nothing matches. Try fewer words or clear the filters.' : 'Nothing has happened yet.'}</p>
          ) : (
            <ul className="bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant">
              {list.entries.map((e) => (
                <li key={e.id} className="p-md grid gap-x-md gap-y-xs md:grid-cols-[minmax(0,1fr)_minmax(0,3fr)_12rem]">
                  <span className="min-w-0 break-words">
                    <span className="block font-bold">{e.who}</span>
                    {e.role && <span className="block text-sm text-on-surface-variant capitalize">{e.role}</span>}
                  </span>
                  <span className="min-w-0 break-words">
                    {e.text}
                    {e.to_time && <span className="block text-sm text-on-surface-variant">From {dayTime(e.from_time)} to {dayTime(e.to_time)}</span>}
                  </span>
                  <span className="text-sm text-on-surface-variant md:text-right">
                    <span className="block">{when(e.at)}</span>
                    {e.ip_address && <span className="block">IP address {e.ip_address}</span>}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <Pages page={page} total={list.total} size={PAGE} onPage={(p) => setParam({ page: String(p) })} />
        </>
      )}
    </AdminLayout>
  );
}
