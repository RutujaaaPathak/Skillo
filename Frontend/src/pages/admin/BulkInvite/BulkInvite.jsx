import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AdminLayout } from '../../../layouts/AdminLayout.jsx';
import { authService } from '../../../services/authService.js';
import { InstitutionSelect } from '../People/InstitutionSelect.jsx';
import { field, primary, secondary } from '../People/people.js';

const BATCH = 10;
const TEMPLATE = [
  ['Name', 'Email', 'Role', 'Department', 'Roll number', 'Student ID', 'Phone', 'Year', 'Division', 'Batch'],
  ['Asha Rao', 'asha@example.com', 'student', 'Computer Engineering', '17', '', '', '3', 'A', '2024-2028'],
];

const people = (n) => `${n} ${n === 1 ? 'person' : 'people'}`;

function saveCsv(name, rows) {
  // A leading = + - @ would run as a formula in Excel.
  const cell = (v) => `"${String(v ?? '').replace(/^[=+\-@\t]/, "'$&").replaceAll('"', '""')}"`;
  const url = URL.createObjectURL(new Blob(['\uFEFF', rows.map((r) => r.map(cell).join(',')).join('\r\n')], { type: 'text/csv' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Rows({ title, note, rows, problems, open }) {
  if (!rows.length) return null;
  return (
    <details open={open} className="bg-surface-container-lowest border border-outline-variant rounded-xl">
      <summary className="p-md font-bold text-primary cursor-pointer">{title} ({rows.length})</summary>
      {note && <p className="px-md pb-sm text-sm text-on-surface-variant">{note}</p>}
      <ul className="border-t border-outline-variant divide-y divide-outline-variant max-h-96 overflow-y-auto" tabIndex={0} aria-label={title}>
        {rows.map((r) => (
          <li key={r.row} className="px-md py-sm grid gap-x-md md:grid-cols-[4rem_minmax(0,1fr)_minmax(0,1fr)] text-sm">
            <span className="text-on-surface-variant">Row {r.row}</span>
            <span className="min-w-0 break-words"><span className="font-bold">{r.person.name || 'No name'}</span><br />{r.person.email || 'No email'}</span>
            <span className={`min-w-0 break-words ${problems ? 'text-error font-bold' : 'text-on-surface-variant'}`}>
              {problems ? r.problems.join('. ') : [r.person.role === 'teacher' ? 'Teacher' : 'Student', r.institution, r.person.branch, r.person.roll_number && `Roll ${r.person.roll_number}`].filter(Boolean).join(', ')}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function Results({ results, onAgain }) {
  const emailed = results.filter((r) => r.emailed).length;
  const links = results.filter((r) => r.link);
  const missed = results.filter((r) => !r.created);
  const failed = links.some((r) => r.problem);
  return (
    <section className="space-y-md">
      <h2 className="text-xl font-bold text-primary">{people(results.length - missed.length)} invited</h2>
      {emailed > 0 && <p>{emailed === 1 ? '1 email was' : `${emailed} emails were`} sent. Each has a link to choose a password, which works once within 7 days.</p>}
      {links.length > 0 && (
        <div className="p-md rounded-lg border-2 border-secondary">
          <p className="font-bold">{failed ? `${people(links.length)} could not be emailed` : `${people(links.length)} to give a link to`}</p>
          <p className="mb-sm">Their accounts are ready. Download the links and pass each one only to its owner, because it lets them set the password. The links work for 7 days and cannot be shown again after you leave this page.</p>
          <button type="button" className={primary} onClick={() => saveCsv('skillo-invite-links.csv', [['Name', 'Email', 'Link'], ...links.map((r) => [r.name, r.email, r.link])])}>Download the links</button>
        </div>
      )}
      {missed.length > 0 && (
        <div>
          <p className="font-bold">Not invited ({missed.length})</p>
          <ul className="text-sm">{missed.map((r) => <li key={r.email} className="break-words">{r.email}: {r.problem}</li>)}</ul>
        </div>
      )}
      <p className="text-sm text-on-surface-variant">Until they choose a password, they show as &ldquo;Email not confirmed&rdquo; in <Link to="/admin/people?status=unconfirmed" className="font-bold text-secondary underline">People</Link>. You can send anyone a new link from there.</p>
      <button type="button" className={secondary} onClick={onAgain}>Invite from another file</button>
    </section>
  );
}

export default function BulkInvite() {
  const [institutions, setInstitutions] = useState([]);
  const [role, setRole] = useState('student');
  const [institution, setInstitution] = useState('');
  const [file, setFile] = useState(null);
  const [checked, setChecked] = useState(null);
  const [byEmail, setByEmail] = useState(true);
  const [checking, setChecking] = useState(false);
  const [sending, setSending] = useState(false);
  const [results, setResults] = useState([]);
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');
  const picker = useRef(null);

  useEffect(() => {
    let alive = true;
    authService.getInstitutions().then((d) => { if (alive) setInstitutions(d); }).catch((e) => { if (alive) setError(e.message || 'Could not load the institutions.'); });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!sending) return undefined;
    const warn = (e) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [sending]);

  // Any change to the choices means the preview is out of date.
  const choose = (set) => (value) => { set(value); setChecked(null); setError(''); };

  async function check(e) {
    e.preventDefault();
    setChecking(true);
    setError('');
    setChecked(null);
    try {
      const data = await authService.adminCheckInvites(file, role, institution);
      setChecked(data);
      setByEmail(data.email_ready);
    } catch (err) {
      // The browser cannot read a file that was changed after it was chosen.
      setError(err.status ? err.message : 'The file could not be sent. If you changed it after choosing it, choose it again.');
    } finally {
      setChecking(false);
    }
  }

  const exists = checked?.people.filter((p) => p.exists) || [];
  const wrong = checked?.people.filter((p) => p.problems.length) || [];
  const ready = checked?.people.filter((p) => !p.exists && !p.problems.length) || [];

  async function send() {
    setSending(true);
    setError('');
    setResults([]);
    const all = [];
    try {
      for (let i = 0; i < ready.length; i += BATCH) {
        all.push(...await authService.adminSendInvites(ready.slice(i, i + BATCH).map((p) => p.person), byEmail));
        setResults([...all]);
      }
    } catch (err) {
      setError(`Stopped after ${all.length} of ${ready.length}: ${err.message || 'the server did not answer'}. Check the same file again to invite the rest. Anyone already added is skipped.`);
    } finally {
      setSending(false);
      if (all.length) setDone(true);
    }
  }

  function again() {
    setDone(false);
    setResults([]);
    setChecked(null);
    setFile(null);
    setError('');
  }

  return (
    <AdminLayout title="Invite people" subtitle="Add many students or teachers from a list. Each person chooses their own password.">
      <div className="max-w-4xl space-y-lg">
        {error && <p role="alert" className="p-md rounded-lg bg-error-container text-on-error-container">{error}</p>}
        {done ? <Results results={results} onAgain={again} /> : (
          <>
            <form onSubmit={check} className="bg-surface-container-lowest border border-outline-variant rounded-xl p-md sm:p-lg space-y-md">
              <div>
                <h2 className="text-xl font-bold text-primary">Choose your list</h2>
                <p className="text-on-surface-variant">
                  An Excel (.xlsx) or CSV file with column titles in the first row. Only Name and Email are needed.{' '}
                  <button type="button" className="font-bold text-secondary underline" onClick={() => saveCsv('skillo-invite-template.csv', TEMPLATE)}>Download an example</button>
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-sm">
                <input ref={picker} type="file" accept=".csv,.xlsx" className="sr-only" tabIndex={-1} aria-hidden="true" onChange={(e) => { if (e.target.files[0]) choose(setFile)(e.target.files[0]); e.target.value = ''; }} />
                <button type="button" className={secondary} disabled={sending} onClick={() => picker.current.click()}>{file ? 'Choose another file' : 'Choose a file'}</button>
                <span className="min-w-0 break-words">{file ? file.name : 'No file chosen'}</span>
              </div>
              <div className="grid sm:grid-cols-2 gap-md">
                <label>
                  <span className="block font-bold mb-xs">They are</span>
                  <select value={role} disabled={sending} onChange={(e) => choose(setRole)(e.target.value)} className={`${field} w-full`}>
                    <option value="student">Students</option>
                    <option value="teacher">Teachers</option>
                  </select>
                </label>
                <label>
                  <span className="block font-bold mb-xs">Institution</span>
                  <InstitutionSelect institutions={institutions} value={institution} disabled={sending} onChange={(e) => choose(setInstitution)(e.target.value)} />
                </label>
              </div>
              <p className="text-sm text-on-surface-variant">If the file has a Role or Institution column, that is used for the rows where it is filled in.</p>
              <button type="submit" className={checked ? secondary : primary} disabled={!file || checking || sending}>{checking ? 'Checking...' : 'Check the file'}</button>
              <p className="text-sm text-on-surface-variant">Checking does not create or send anything.</p>
            </form>

            {checked && (
              <section className="space-y-md">
                <h2 role="status" className="text-xl font-bold text-primary">{ready.length ? `${people(ready.length)} ready to invite` : 'Nobody in this file can be invited yet'}</h2>
                <Rows title="Need fixing" note="These rows are left out. To include them, correct the file, choose it again and check it." rows={wrong} problems open />
                <Rows title="Already have an account" note="Nothing changes for them." rows={exists} />
                <Rows title="Ready" rows={ready} open={!wrong.length} />
                {ready.length > 0 && (
                  <div className="bg-surface-container-lowest border border-outline-variant rounded-xl p-md sm:p-lg space-y-md">
                    <fieldset disabled={sending} className="space-y-sm">
                      <legend className="font-bold mb-xs">How should they get their link?</legend>
                      <label className="flex items-start gap-sm">
                        <input type="radio" name="how" className="mt-1 accent-primary" checked={byEmail} disabled={!checked.email_ready} onChange={() => setByEmail(true)} />
                        <span>Email it to each person{!checked.email_ready && <span className="block text-sm text-on-surface-variant">Email is not set up on this server.</span>}</span>
                      </label>
                      <label className="flex items-start gap-sm">
                        <input type="radio" name="how" className="mt-1 accent-primary" checked={!byEmail} onChange={() => setByEmail(false)} />
                        <span>Give me a file with the links, and I will pass them on</span>
                      </label>
                    </fieldset>
                    {sending ? (
                      <div>
                        <p className="mb-xs">{results.length} of {ready.length} done. Keep this page open.</p>
                        <progress className="w-full accent-primary" value={results.length} max={ready.length} aria-label="Invites done" />
                      </div>
                    ) : <button type="button" className={primary} disabled={checking} onClick={send}>Invite {people(ready.length)}</button>}
                  </div>
                )}
              </section>
            )}
          </>
        )}
      </div>
    </AdminLayout>
  );
}
