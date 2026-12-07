import { useEffect, useRef, useState } from 'react';
import { field, primary, secondary } from '../People/people.js';

// A small form in a window. `fields` are { name, label, required, max, hint };
// `save` gets the values and the window closes when it succeeds.
export default function FormDialog({ title, note, fields, start = {}, yes = 'Save', save, onClose }) {
  const dialog = useRef(null);
  const [values, setValues] = useState(() => Object.fromEntries(fields.map((f) => [f.name, start[f.name] || ''])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => { dialog.current?.showModal(); }, []);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await save(Object.fromEntries(Object.entries(values).map(([k, v]) => [k, v.trim()])));
      dialog.current?.close();
    } catch (err) {
      setError(err.message || 'That did not work. Try again.');
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} aria-labelledby="form-title" onClose={onClose} className="m-auto w-[min(32rem,calc(100vw-1.5rem))] max-h-[calc(100dvh-1.5rem)] rounded-xl bg-surface-container-lowest text-on-surface backdrop:bg-black/50">
      <form onSubmit={submit} className="p-md sm:p-lg space-y-md">
        <h2 id="form-title" className="text-xl font-bold text-primary break-words">{title}</h2>
        {note && <p className="text-on-surface-variant">{note}</p>}
        {error && <p role="alert" className="p-sm rounded-lg bg-error-container text-on-error-container">{error}</p>}
        {fields.map((f) => (
          <label key={f.name} className="block">
            <span className="block font-bold mb-xs">{f.label}{!f.required && <span className="font-normal text-on-surface-variant"> (optional)</span>}</span>
            <input
              value={values[f.name]} required={f.required} pattern={f.required ? '.*\\S.*' : undefined} title={f.required ? `Enter the ${f.label.toLowerCase()}` : undefined}
              maxLength={f.max} autoComplete="off" onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))} className={`${field} w-full`}
            />
            {f.hint && <span className="text-sm text-on-surface-variant">{f.hint}</span>}
          </label>
        ))}
        <div className="flex flex-wrap gap-sm">
          <button type="submit" className={primary} disabled={busy}>{busy ? 'Saving...' : yes}</button>
          <button type="button" className={secondary} disabled={busy} onClick={() => dialog.current.close()}>Cancel</button>
        </div>
      </form>
    </dialog>
  );
}
