import { useEffect, useRef, useState } from 'react';
import { adminService } from '../../../services/adminService.js';
import { field, primary, secondary } from '../People/people.js';

const label = 'block font-bold mb-xs';

// Write a new announcement, or change `post`.
export default function AnnouncementDialog({ post, institutions, onSaved, onClose }) {
  const dialog = useRef(null);
  const [values, setValues] = useState(() => ({
    title: post?.title || '', content: post?.content || '', audience: post?.audience || 'everyone',
    institution_id: post?.institution_id ?? null, department_id: post?.department_id ?? null,
  }));
  const [place, setPlace] = useState(null); // the chosen institution's departments
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => { dialog.current?.showModal(); }, []);

  const chosen = values.institution_id;
  useEffect(() => {
    if (!chosen) return undefined;
    let alive = true;
    adminService.getInstitution(chosen)
      .then((d) => { if (alive) setPlace(d); })
      .catch(() => { if (alive) setError('Could not load the departments. Choose the institution again.'); });
    return () => { alive = false; };
  }, [chosen]);
  const departments = place?.id === chosen ? place.departments : null;

  const set = (changes) => setValues((v) => ({ ...v, ...changes }));
  // A deactivated place is only offered where it is already chosen.
  const offered = (rows, id) => rows.filter((r) => r.is_active || r.id === id);

  async function submit(e) {
    e.preventDefault();
    if (!values.title.trim() || !values.content.trim()) {
      setError('Write a title and a message.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      await (post ? adminService.updateAnnouncement(post.id, values) : adminService.createAnnouncement(values));
      onSaved(values.title.trim());
      dialog.current?.close();
    } catch (err) {
      setError((err.status && err.message) || 'The server did not answer. Your text is still here. Try again.');
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} aria-labelledby="announcement-title" onClose={onClose} className="m-auto w-[min(40rem,calc(100vw-1.5rem))] max-h-[calc(100dvh-1.5rem)] rounded-xl bg-surface-container-lowest text-on-surface backdrop:bg-black/50">
      <form onSubmit={submit} className="p-md sm:p-lg space-y-md">
        <h2 id="announcement-title" className="text-xl font-bold text-primary">{post ? 'Edit announcement' : 'New announcement'}</h2>
        <label className="block">
          <span className={label}>Title</span>
          <input value={values.title} required maxLength={255} autoComplete="off" onChange={(e) => set({ title: e.target.value })} className={`${field} w-full`} />
        </label>
        <label className="block">
          <span className={label}>Message</span>
          <textarea value={values.content} required maxLength={5000} rows={6} onChange={(e) => set({ content: e.target.value })} className={`${field} w-full h-auto! py-sm`} />
        </label>
        <div className="grid gap-md sm:grid-cols-2">
          <label className="block">
            <span className={label}>For</span>
            <select value={values.audience} onChange={(e) => set({ audience: e.target.value })} className={`${field} w-full`}>
              <option value="everyone">Students and teachers</option>
              <option value="students">Students only</option>
              <option value="teachers">Teachers only</option>
            </select>
          </label>
          <label className="block">
            <span className={label}>Institution</span>
            <select value={chosen ?? ''} onChange={(e) => set({ institution_id: Number(e.target.value) || null, department_id: null })} className={`${field} w-full`}>
              <option value="">All institutions</option>
              {offered(institutions, chosen).map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
            </select>
          </label>
          {departments?.length > 0 && (
            <label className="block sm:col-start-2">
              <span className={label}>Department</span>
              <select value={values.department_id ?? ''} onChange={(e) => set({ department_id: Number(e.target.value) || null })} className={`${field} w-full`}>
                <option value="">All departments</option>
                {offered(departments, values.department_id).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </label>
          )}
        </div>
        {error && <p role="alert" className="p-sm rounded-lg bg-error-container text-on-error-container">{error}</p>}
        <div className="flex flex-wrap gap-sm">
          <button type="submit" className={primary} disabled={busy}>{busy ? 'Saving...' : post ? 'Save' : 'Post'}</button>
          <button type="button" className={secondary} disabled={busy} onClick={() => dialog.current.close()}>Cancel</button>
        </div>
      </form>
    </dialog>
  );
}
