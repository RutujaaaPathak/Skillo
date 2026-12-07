import { useEffect, useState } from 'react';
import { api } from '../services/api.js';

const FIRST = 2;

// The announcements meant for this person. Takes no room when there are none.
export default function Announcements() {
  const [list, setList] = useState([]);
  const [all, setAll] = useState(false);

  useEffect(() => {
    let alive = true;
    api.get('/announcements').then((d) => { if (alive) setList(d || []); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  if (!list.length) return null;
  return (
    <section aria-labelledby="announcements" className="bg-surface-container-lowest border border-outline-variant rounded-xl p-gutter mb-lg">
      <h2 id="announcements" className="text-xl font-bold text-primary">Announcements</h2>
      <ul className="divide-y divide-outline-variant">
        {(all ? list : list.slice(0, FIRST)).map((a) => (
          <li key={a.id} className="py-md last:pb-0">
            <h3 className="font-bold break-words">{a.title}</h3>
            <p className="text-sm text-on-surface-variant">{new Date(a.created_at).toLocaleDateString([], { dateStyle: 'medium' })}</p>
            <p className="mt-xs max-w-3xl whitespace-pre-line break-words">{a.content}</p>
          </li>
        ))}
      </ul>
      {list.length > FIRST && (
        <button type="button" aria-expanded={all} onClick={() => setAll(!all)} className="mt-md font-bold text-secondary underline">
          {all ? 'Show fewer' : `Show all ${list.length}`}
        </button>
      )}
    </section>
  );
}
