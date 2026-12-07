import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AdminLayout } from '../../../layouts/AdminLayout.jsx';
import { adminService } from '../../../services/adminService.js';
import Pages from '../Pages.jsx';
import { primary, secondary, when } from '../People/people.js';
import AnnouncementDialog from './AnnouncementDialog.jsx';

const PAGE = 25;
const AUDIENCE = { everyone: 'Students and teachers', students: 'Students', teachers: 'Teachers' };

const reach = (a) => `${AUDIENCE[a.audience]}, ${[a.department, a.institution || 'all institutions'].filter(Boolean).join(', ')}`;

function Post({ post, busy, onEdit, onSwitch }) {
  return (
    <li className="p-md">
      <h3 className="font-bold break-words">{post.title}</h3>
      <p className="mt-xs max-w-3xl whitespace-pre-line break-words">{post.content}</p>
      <div className="mt-sm flex flex-wrap items-center gap-md">
        <div className="min-w-0 flex-1 basis-60 text-sm text-on-surface-variant break-words">
          <p>For: {reach(post)}</p>
          <p>Posted by {post.author || 'a deleted account'}, {when(post.created_at)}</p>
        </div>
        <div className="flex gap-sm">
          <button type="button" className={secondary} disabled={busy} aria-label={`Edit ${post.title}`} onClick={onEdit}>Edit</button>
          <button type="button" className={secondary} disabled={busy} aria-label={`${post.is_active ? 'Take down' : 'Put back'} ${post.title}`} onClick={onSwitch}>{post.is_active ? 'Take down' : 'Put back'}</button>
        </div>
      </div>
    </li>
  );
}

export default function Announcements() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Math.floor(Number(params.get('page'))) || 1);
  const [list, setList] = useState(null);
  const [institutions, setInstitutions] = useState([]);
  const [version, setVersion] = useState(0); // goes up when one changed
  const [editing, setEditing] = useState(null); // a post, or {} for a new one
  const [busyId, setBusyId] = useState(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let alive = true;
    adminService.getAnnouncements({ skip: (page - 1) * PAGE, limit: PAGE })
      .then((d) => { if (alive) { setList(d); setError(''); } })
      .catch((e) => { if (alive) setError((e.status && e.message) || 'The server did not answer.'); });
    return () => { alive = false; };
  }, [page, version]);

  useEffect(() => {
    let alive = true;
    adminService.getInstitutions().then((d) => { if (alive) setInstitutions(d); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  function changed(text) {
    setNotice(text);
    setVersion((v) => v + 1);
  }

  async function switchPost(post) {
    setBusyId(post.id);
    setNotice('');
    setError('');
    try {
      await adminService.updateAnnouncement(post.id, { is_active: !post.is_active });
      changed(post.is_active ? `"${post.title}" is taken down. Nobody sees it any more.` : `"${post.title}" is showing again.`);
    } catch (e) {
      setError((e.status && e.message) || 'The server did not answer. Try again.');
    } finally {
      setBusyId(null);
    }
  }

  const groups = [
    ['Showing now', (list?.announcements || []).filter((a) => a.is_active)],
    ['Taken down', (list?.announcements || []).filter((a) => !a.is_active)],
  ].filter(([, rows]) => rows.length);

  return (
    <AdminLayout title="Announcements" subtitle="People see the 10 latest ones meant for them on their dashboard.">
      {/* Sticky, because the list is long. */}
      <div role="status" className="sticky top-20 z-10">{notice && <p className="mb-md p-md rounded-lg bg-tertiary-fixed text-on-tertiary-fixed">{notice}</p>}</div>
      {error && <p role="alert" className="sticky top-20 z-10 mb-md p-md rounded-lg bg-error-container text-on-error-container">{error}</p>}
      <button type="button" className={`${primary} mb-lg`} onClick={() => { setNotice(''); setEditing({}); }}>New announcement</button>

      {!list ? !error && <p className="py-xl text-center text-on-surface-variant">Loading announcements...</p> : (
        <>
          {!groups.length && <p className="py-xl text-center text-on-surface-variant">{list.total ? 'This page is empty. Go back a page.' : 'Nothing has been posted yet.'}</p>}
          {groups.map(([title, rows]) => (
            <section key={title} className="mb-lg">
              <h2 className="text-xl font-bold text-primary mb-sm">{title}</h2>
              <ul className="bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant">
                {rows.map((a) => <Post key={a.id} post={a} busy={busyId === a.id} onEdit={() => { setNotice(''); setEditing(a); }} onSwitch={() => switchPost(a)} />)}
              </ul>
            </section>
          ))}
          <Pages page={page} total={list.total} size={PAGE} onPage={(p) => setParams({ page: String(p) })} />
        </>
      )}

      {editing && (
        <AnnouncementDialog
          post={editing.id ? editing : null} institutions={institutions} onClose={() => setEditing(null)}
          onSaved={(title) => changed(editing.id ? `"${title}" is saved.` : `"${title}" is posted.`)}
        />
      )}
    </AdminLayout>
  );
}
