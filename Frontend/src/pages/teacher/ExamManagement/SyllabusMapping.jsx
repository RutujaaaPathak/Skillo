import { useEffect, useMemo, useState } from 'react'
import TeacherShell, { Icon, StatCard } from '../../../components/TeacherShell.jsx'
import { syllabusService } from '../../../services/syllabusService.js'
import AIGenerateModal from './AIGenerateModal.jsx'

// The syllabus, and how well the question bank covers it: which topics
// have no questions yet, which have only a few, and how the class did.

const EMPTY_FORM = { subject: '', topic: '', chapter: '', unit: '', description: '', learning_outcomes: '' }

const STATUS = {
  gap: { label: 'No questions yet', icon: 'error_outline', cls: 'bg-error-container text-error' },
  thin: { label: 'Only a few questions', icon: 'warning_amber', cls: 'bg-secondary-fixed text-on-surface' },
  covered: { label: 'Covered', icon: 'check_circle', cls: 'bg-tertiary-fixed text-on-tertiary-container' },
}

const FILTERS = [
  ['all', 'All topics'],
  ['gap', 'No questions yet'],
  ['thin', 'Only a few'],
  ['covered', 'Covered'],
]

const pct = (n) => (n == null ? '—' : `${Math.round(n * 10) / 10}%`)
const shortDate = (d) => new Date(d).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })

function StatusChip({ status }) {
  const s = STATUS[status]
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-bold px-2 py-0.5 rounded-full whitespace-nowrap ${s.cls}`}>
      <Icon className="text-sm">{s.icon}</Icon>{s.label}
    </span>
  )
}

// ── Import a whole syllabus: paste or upload, check, save ──

function ImportModal({ subjects, defaultSubject, onClose, onImported }) {
  const [subject, setSubject] = useState(defaultSubject || '')
  const [text, setText] = useState('')
  const [file, setFile] = useState(null)
  const [rows, setRows] = useState(null) // [{ ...entry, keep }]
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function read() {
    setError('')
    if (!subject.trim()) { setError('Enter the subject this syllabus is for.'); return }
    if (!file && !text.trim()) { setError('Paste the syllabus text or choose a file.'); return }
    setBusy(true)
    try {
      const res = await syllabusService.previewImport({ subject: subject.trim(), text, file })
      setRows(res.entries.map(e => ({ ...e, keep: !e.exists })))
    } catch (err) {
      setError(err.message || 'The syllabus could not be read.')
    } finally {
      setBusy(false)
    }
  }

  async function save() {
    const chosen = rows.filter(r => r.keep && r.topic.trim())
    if (!chosen.length) { setError('Tick at least one topic to add.'); return }
    setBusy(true)
    setError('')
    try {
      const res = await syllabusService.importTopics(subject.trim(), chosen.map(({ unit, chapter, topic, description }) => ({ unit, chapter, topic: topic.trim(), description })))
      onImported(subject.trim(), res)
    } catch (err) {
      setError(err.message || 'The topics could not be saved.')
      setBusy(false)
    }
  }

  const update = (i, patch) => setRows(rs => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  const keepCount = rows ? rows.filter(r => r.keep && r.topic.trim()).length : 0

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-md" onClick={() => !busy && onClose()}>
      <div role="dialog" aria-modal="true" aria-labelledby="import-title" className="bg-surface-container-lowest rounded-2xl shadow-xl w-full max-w-3xl max-h-[90vh] flex flex-col" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between p-lg border-b border-outline-variant">
          <div>
            <h2 id="import-title" className="text-xl font-bold text-primary">Import a syllabus</h2>
            <p className="text-sm text-on-surface-variant">{rows ? 'Check the topics we found, then add them.' : 'Paste your syllabus or upload it. You check the topics before anything is saved.'}</p>
          </div>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="p-2 hover:bg-surface-container-low rounded-full"><Icon>close</Icon></button>
        </div>

        <div className="p-lg space-y-md overflow-y-auto">
          {!rows ? (
            <>
              <label className="block">
                <span className="text-xs font-bold text-on-surface-variant block mb-xs">Subject *</span>
                <input list="syllabus-subjects" className="input" value={subject} onChange={e => setSubject(e.target.value)} placeholder="e.g. Data Structures" />
                <datalist id="syllabus-subjects">{subjects.map(s => <option key={s} value={s} />)}</datalist>
              </label>
              <label className="block">
                <span className="text-xs font-bold text-on-surface-variant block mb-xs">Syllabus text</span>
                <textarea className="input min-h-[220px] font-mono text-sm" value={text} onChange={e => setText(e.target.value)} disabled={!!file}
                  placeholder={'Unit 1: Introduction\n- Abstract data types\n- Complexity analysis\nUnit 2: Linear structures\nArrays, Linked lists, Stacks, Queues'} />
                <span className="text-xs text-on-surface-variant mt-xs block">
                  Units, modules and chapters become headings; every other line is a topic. Lists separated by commas are split. Textbooks and references are left out.
                </span>
              </label>
              <div className="flex flex-wrap items-center gap-sm">
                <label className="btn-secondary px-md py-sm inline-flex items-center gap-xs cursor-pointer">
                  <Icon className="text-base">upload_file</Icon>{file ? 'Choose another file' : 'Or upload a file'}
                  <input type="file" accept=".txt,.md,.docx,.pdf" className="sr-only" onChange={e => setFile(e.target.files?.[0] || null)} />
                </label>
                {file ? (
                  <span className="text-sm text-on-surface inline-flex items-center gap-xs">
                    {file.name}
                    <button type="button" onClick={() => setFile(null)} className="text-secondary font-bold hover:underline">Remove</button>
                  </span>
                ) : <span className="text-xs text-on-surface-variant">.txt, .docx or .pdf</span>}
              </div>
            </>
          ) : (
            <>
              <p className="text-sm text-on-surface">
                Found <b>{rows.length}</b> topic{rows.length === 1 ? '' : 's'} for <b>{subject}</b>.
                {rows.some(r => r.exists) && ' Topics already in your syllabus are unticked.'}
              </p>
              <ul className="border border-outline-variant rounded-lg divide-y divide-outline-variant">
                {rows.map((r, i) => {
                  const heading = [r.unit, r.chapter].filter(Boolean).join(' › ')
                  const prev = i > 0 ? [rows[i - 1].unit, rows[i - 1].chapter].filter(Boolean).join(' › ') : null
                  return (
                    <li key={i}>
                      {heading && heading !== prev && <p className="px-md pt-sm text-xs font-bold text-on-surface-variant">{heading}</p>}
                      <div className="flex items-center gap-sm px-md py-1.5">
                        <input type="checkbox" checked={r.keep} onChange={e => update(i, { keep: e.target.checked })} aria-label={`Add ${r.topic}`} className="rounded" />
                        <input className="input h-8 text-sm flex-1" value={r.topic} onChange={e => update(i, { topic: e.target.value })} aria-label="Topic name" />
                        {r.exists && <span className="text-xs text-on-surface-variant whitespace-nowrap">Already in syllabus</span>}
                      </div>
                      {r.description && <p className="px-md pb-1.5 pl-[3.25rem] text-xs text-on-surface-variant">{r.description}</p>}
                    </li>
                  )
                })}
              </ul>
            </>
          )}
          {error && <p className="text-error text-sm font-bold" role="alert">{error}</p>}
        </div>

        <div className="flex justify-between gap-sm p-lg border-t border-outline-variant">
          {rows ? (
            <button type="button" onClick={() => { setRows(null); setError('') }} disabled={busy} className="px-md py-sm text-sm font-bold text-on-surface-variant hover:bg-surface-container-high rounded-lg">Back</button>
          ) : <span />}
          <div className="flex gap-sm">
            <button type="button" onClick={onClose} disabled={busy} className="px-md py-sm text-sm font-bold text-on-surface-variant hover:bg-surface-container-high rounded-lg">Cancel</button>
            {rows ? (
              <button type="button" onClick={save} disabled={busy || keepCount === 0} className="btn-primary px-lg py-sm">
                {busy ? 'Adding...' : `Add ${keepCount} topic${keepCount === 1 ? '' : 's'}`}
              </button>
            ) : (
              <button type="button" onClick={read} disabled={busy} className="btn-primary px-lg py-sm">{busy ? 'Reading...' : 'Find topics'}</button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

export default function SyllabusMapping({ page, setPage }) {
  const [filterSubject, setFilterSubject] = useState('')
  const [subjects, setSubjects] = useState([])
  const [reload, setReload] = useState(0)
  const [coverage, setCoverage] = useState({ key: null, data: null, error: '' })
  const [statusFilter, setStatusFilter] = useState('all')
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState(EMPTY_FORM)
  const [editingId, setEditingId] = useState(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [showImport, setShowImport] = useState(false)
  const [generateFor, setGenerateFor] = useState(null)
  const [notice, setNotice] = useState('')

  const key = `${filterSubject}|${reload}`
  useEffect(() => {
    let cancelled = false
    syllabusService.coverage(filterSubject || undefined)
      .then(data => { if (!cancelled) setCoverage({ key, data, error: '' }) })
      .catch(err => { if (!cancelled) setCoverage({ key, data: null, error: err.message || 'Could not load your syllabus.' }) })
    syllabusService.listSubjects().then(d => { if (!cancelled) setSubjects(d) }).catch(() => {})
    return () => { cancelled = true }
  }, [key, filterSubject])

  const refresh = () => setReload(n => n + 1)
  const ready = coverage.key === key
  const data = ready ? coverage.data : null

  // Subject › unit › chapter, in syllabus order.
  const groups = useMemo(() => {
    if (!data) return []
    const out = []
    for (const t of data.topics) {
      if (statusFilter !== 'all' && t.status !== statusFilter) continue
      const heading = [filterSubject ? null : t.subject, t.unit, t.chapter].filter(Boolean).join(' › ') || 'Topics'
      const last = out[out.length - 1]
      if (last && last.heading === heading) last.topics.push(t)
      else out.push({ heading, topics: [t] })
    }
    return out
  }, [data, statusFilter, filterSubject])

  function openAdd(prefill = {}) {
    setForm({ ...EMPTY_FORM, subject: filterSubject, ...prefill })
    setEditingId(null)
    setError('')
    setShowForm(true)
  }

  async function startEdit(id) {
    setError('')
    try {
      const e = await syllabusService.getById(id)
      setForm({
        subject: e.subject || '', topic: e.topic || '', chapter: e.chapter || '', unit: e.unit || '',
        description: e.description || '', learning_outcomes: e.learning_outcomes || '',
      })
      setEditingId(id)
      setShowForm(true)
    } catch (err) {
      setNotice(err.message || 'This topic could not be opened.')
    }
  }

  function closeForm() {
    setShowForm(false)
    setForm(EMPTY_FORM)
    setEditingId(null)
    setError('')
  }

  async function handleSubmit(e) {
    e.preventDefault()
    if (!form.subject.trim() || !form.topic.trim()) {
      setError('Subject and topic are required.')
      return
    }
    setSaving(true)
    setError('')
    try {
      if (editingId) await syllabusService.update(editingId, form)
      else await syllabusService.create(form)
      closeForm()
      refresh()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function handleDelete(t) {
    if (!confirm(`Remove "${t.topic}" from your syllabus? Its questions stay in the question bank.`)) return
    try {
      await syllabusService.delete(t.syllabus_id)
      refresh()
    } catch (err) {
      setNotice(err.message)
    }
  }

  // Ticking a topic changes only that topic, so nothing is loaded again.
  async function toggleTaught(t) {
    try {
      const saved = await syllabusService.update(t.syllabus_id, { completed: !t.completed })
      setCoverage(c => {
        if (!c.data) return c
        const topics = c.data.topics.map(x => (x.syllabus_id === saved.id ? { ...x, completed: saved.completed } : x))
        return { ...c, data: { ...c.data, topics, summary: { ...c.data.summary, completed: topics.filter(x => x.completed).length } } }
      })
    } catch (err) {
      setNotice(err.message || 'This topic could not be saved.')
    }
  }

  async function addOutside(o) {
    try {
      await syllabusService.create({ subject: o.subject, topic: o.topic })
      setNotice(`Added "${o.topic}" to your ${o.subject} syllabus.`)
      refresh()
    } catch (err) {
      setNotice(err.message)
    }
  }

  function imported(subject, res) {
    setShowImport(false)
    setNotice(`Added ${res.created} topic${res.created === 1 ? '' : 's'} to ${subject}${res.skipped ? ` (${res.skipped} already there)` : ''}.`)
    refresh()
  }

  const s = data?.summary

  return (
    <TeacherShell page={page} setPage={setPage} title="Curriculum">
      <div className="flex flex-wrap justify-between items-end gap-md mb-lg">
        <div>
          <h1 className="text-4xl font-extrabold text-primary">Syllabus & coverage</h1>
          <p className="text-on-surface-variant">Your syllabus topics, and how well your question bank covers each one.</p>
        </div>
        <div className="flex gap-sm">
          <button type="button" onClick={() => setShowImport(true)} className="btn-secondary px-md py-sm flex items-center gap-xs">
            <Icon className="text-sm">upload_file</Icon>Import syllabus
          </button>
          <button type="button" onClick={() => openAdd()} className="btn-primary px-md py-sm flex items-center gap-xs">
            <Icon className="text-sm">add_circle</Icon>Add topic
          </button>
        </div>
      </div>

      {notice && (
        <div className="mb-md rounded-lg bg-surface-container-high p-sm text-label-md text-on-surface flex justify-between items-center gap-sm" role="status">
          {notice}
          <button type="button" onClick={() => setNotice('')} aria-label="Dismiss" className="p-1 rounded-full hover:bg-surface-container-highest"><Icon className="text-base">close</Icon></button>
        </div>
      )}

      {subjects.length > 0 && (
        <div className="flex gap-sm mb-lg flex-wrap" role="group" aria-label="Subject">
          <button type="button" aria-pressed={!filterSubject} onClick={() => setFilterSubject('')} className={`pill cursor-pointer ${!filterSubject ? 'bg-secondary-container text-white' : 'bg-surface-container-high text-on-surface-variant hover:bg-surface-container-highest'}`}>All</button>
          {subjects.map(x => (
            <button type="button" key={x.subject} aria-pressed={filterSubject === x.subject} onClick={() => setFilterSubject(x.subject)} className={`pill cursor-pointer ${filterSubject === x.subject ? 'bg-secondary-container text-white' : 'bg-surface-container-high text-on-surface-variant hover:bg-surface-container-highest'}`}>
              {x.subject} ({x.topic_count})
            </button>
          ))}
        </div>
      )}

      {!ready ? (
        <div className="text-center py-xl text-on-surface-variant" role="status">Loading your syllabus...</div>
      ) : coverage.error ? (
        <div className="rounded-lg bg-error-container p-sm text-label-md text-error font-bold" role="alert">{coverage.error}</div>
      ) : s.topics === 0 ? (
        <div className="card p-xl text-center space-y-sm">
          <Icon className="text-5xl text-on-surface-variant">menu_book</Icon>
          <p className="text-lg font-bold text-primary">No syllabus yet</p>
          <p className="text-on-surface-variant">Import your syllabus to see which topics your question bank covers, and generate questions for the gaps.</p>
          <div className="flex justify-center gap-sm pt-sm">
            <button type="button" onClick={() => setShowImport(true)} className="btn-primary px-lg py-sm">Import syllabus</button>
            <button type="button" onClick={() => openAdd()} className="btn-secondary px-lg py-sm">Add one topic</button>
          </div>
        </div>
      ) : (
        <div className="space-y-lg">
          <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-gutter">
            <StatCard label="Taught so far" value={pct((s.completed / s.topics) * 100)} hint={`${s.completed} of ${s.topics} topics`} />
            <StatCard label="Topics with questions" value={pct(s.coverage)} hint={`${s.covered + s.thin} of ${s.topics} topics`} />
            <StatCard label="No questions yet" value={String(s.gaps)} hint={s.gaps ? 'Generate or add questions' : 'Every topic has questions'} />
            <StatCard label="Only a few questions" value={String(s.thin)} hint="Fewer than 3 to choose from" />
            <StatCard label="Questions in the bank" value={String(s.questions_in_syllabus)}
              hint={s.questions_outside ? `${s.questions_outside} more on topics outside the syllabus` : 'All on syllabus topics'} />
          </div>

          <section className="card overflow-hidden" aria-labelledby="topics-title">
            <div className="flex flex-wrap items-center justify-between gap-md p-md border-b border-outline-variant">
              <h2 id="topics-title" className="text-xl font-bold text-primary">Topics</h2>
              <div className="flex flex-wrap gap-xs" role="group" aria-label="Show">
                {FILTERS.map(([k, label]) => (
                  <button key={k} type="button" aria-pressed={statusFilter === k} onClick={() => setStatusFilter(k)}
                    className={`px-sm py-1 rounded-full text-xs font-bold border ${statusFilter === k ? 'bg-primary text-on-primary border-primary' : 'border-outline-variant text-on-surface-variant hover:bg-surface-container-low'}`}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
            {groups.length === 0 ? (
              <p className="p-xl text-center text-on-surface-variant">No topics match this filter.</p>
            ) : groups.map(g => (
              <div key={g.heading}>
                <h3 className="px-md py-xs bg-surface-container-low text-xs font-bold text-on-surface-variant border-b border-outline-variant flex justify-between gap-md">
                  <span>{g.heading}</span>
                  <span>{g.topics.filter(t => t.completed).length} of {g.topics.length} taught</span>
                </h3>
                <ul className="divide-y divide-outline-variant/60">
                  {g.topics.map(t => (
                    <li key={t.syllabus_id} className="px-md py-sm flex flex-wrap items-center gap-md">
                      <div className="flex-1 min-w-[14rem]">
                        <p className="font-bold text-on-surface">{t.topic}</p>
                        <p className="text-xs text-on-surface-variant">
                          {t.questions === 0 ? 'No questions in the bank' : (
                            <>
                              {t.questions} question{t.questions === 1 ? '' : 's'}: {t.easy} easy, {t.medium} medium, {t.hard} hard
                              {' • '}{t.mcq} MCQ, {t.written} written
                            </>
                          )}
                        </p>
                        <p className="text-xs text-on-surface-variant">
                          {t.exams_used ? `Tested in ${t.exams_used} exam${t.exams_used === 1 ? '' : 's'}, last on ${shortDate(t.last_tested)}` : 'Not tested in an exam yet'}
                          {t.class_average != null && ` • class scored ${pct(t.class_average)}`}
                        </p>
                      </div>
                      <label className="inline-flex items-center gap-xs text-sm text-on-surface cursor-pointer">
                        <input type="checkbox" checked={t.completed} onChange={() => toggleTaught(t)} aria-label={`${t.topic} taught`} className="w-4 h-4" />
                        Taught
                      </label>
                      <StatusChip status={t.status} />
                      <div className="flex items-center gap-xs">
                        <button type="button" onClick={() => setGenerateFor(t)}
                          className={`${t.status === 'covered' ? 'text-secondary font-bold hover:underline text-sm px-xs' : 'btn-secondary px-sm py-1 text-sm'} inline-flex items-center gap-1`}>
                          <Icon className="text-sm">auto_awesome</Icon>Generate questions
                        </button>
                        <button type="button" onClick={() => startEdit(t.syllabus_id)} aria-label={`Edit ${t.topic}`} className="p-2 hover:bg-surface-container-high rounded-full"><Icon className="text-sm">edit</Icon></button>
                        <button type="button" onClick={() => handleDelete(t)} aria-label={`Remove ${t.topic}`} className="p-2 hover:bg-surface-container-high rounded-full"><Icon className="text-sm">delete</Icon></button>
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </section>

          {data.outside.length > 0 && (
            <section className="card p-md" aria-labelledby="outside-title">
              <h2 id="outside-title" className="text-xl font-bold text-primary">Question topics not in your syllabus</h2>
              <p className="text-sm text-on-surface-variant mb-md">Your bank has questions on these topics, but the syllabus doesn't list them. Add them, or check the topic name matches the syllabus.</p>
              <ul className="divide-y divide-outline-variant/60">
                {data.outside.map(o => (
                  <li key={`${o.subject}|${o.topic}`} className="py-sm flex items-center justify-between gap-md">
                    <span className="text-sm text-on-surface">{o.topic} <span className="text-on-surface-variant">• {o.subject} • {o.questions} question{o.questions === 1 ? '' : 's'}</span></span>
                    <button type="button" onClick={() => addOutside(o)} className="text-secondary font-bold text-sm hover:underline whitespace-nowrap">Add to syllabus</button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}

      {showForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={closeForm}>
          <div role="dialog" aria-modal="true" aria-labelledby="topic-form-title" className="bg-white rounded-2xl shadow-xl w-full max-w-xl max-h-[90vh] overflow-y-auto m-4" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between p-lg border-b border-outline-variant">
              <h2 id="topic-form-title" className="text-xl font-bold text-primary">{editingId ? 'Edit topic' : 'Add topic'}</h2>
              <button type="button" onClick={closeForm} aria-label="Close" className="p-2 hover:bg-surface-container-low rounded-full"><Icon>close</Icon></button>
            </div>
            <form onSubmit={handleSubmit} className="p-lg space-y-md">
              <div className="grid grid-cols-2 gap-md">
                <label className="block">
                  <span className="text-xs font-bold text-on-surface-variant block mb-xs">Subject *</span>
                  <input value={form.subject} onChange={e => setForm(f => ({ ...f, subject: e.target.value }))} className="input" placeholder="e.g. Physics" />
                </label>
                <label className="block">
                  <span className="text-xs font-bold text-on-surface-variant block mb-xs">Topic *</span>
                  <input value={form.topic} onChange={e => setForm(f => ({ ...f, topic: e.target.value }))} className="input" placeholder="e.g. Thermodynamics" />
                </label>
              </div>
              <div className="grid grid-cols-2 gap-md">
                <label className="block">
                  <span className="text-xs font-bold text-on-surface-variant block mb-xs">Unit</span>
                  <input value={form.unit} onChange={e => setForm(f => ({ ...f, unit: e.target.value }))} className="input" placeholder="e.g. Unit 3" />
                </label>
                <label className="block">
                  <span className="text-xs font-bold text-on-surface-variant block mb-xs">Chapter</span>
                  <input value={form.chapter} onChange={e => setForm(f => ({ ...f, chapter: e.target.value }))} className="input" placeholder="e.g. Chapter 5" />
                </label>
              </div>
              <label className="block">
                <span className="text-xs font-bold text-on-surface-variant block mb-xs">Description</span>
                <textarea value={form.description} onChange={e => setForm(f => ({ ...f, description: e.target.value }))} className="input min-h-14" placeholder="Brief description of this topic..." />
              </label>
              <label className="block">
                <span className="text-xs font-bold text-on-surface-variant block mb-xs">Learning outcomes</span>
                <textarea value={form.learning_outcomes} onChange={e => setForm(f => ({ ...f, learning_outcomes: e.target.value }))} className="input min-h-14" placeholder="e.g. Understand the laws of thermodynamics" />
              </label>
              <p className="text-xs text-on-surface-variant">The description and outcomes guide AI question generation for this topic.</p>
              {error && <p className="text-error text-sm font-bold" role="alert">{error}</p>}
              <div className="flex justify-end gap-sm pt-md border-t border-outline-variant">
                <button type="button" onClick={closeForm} className="btn-secondary px-lg py-sm">Cancel</button>
                <button type="submit" disabled={saving} className="btn-primary px-lg py-sm">{saving ? 'Saving...' : editingId ? 'Save changes' : 'Add topic'}</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {showImport && (
        <ImportModal subjects={subjects.map(x => x.subject)} defaultSubject={filterSubject}
          onClose={() => setShowImport(false)} onImported={imported} />
      )}

      {generateFor && (
        <AIGenerateModal
          initial={{ subject: generateFor.subject, topic: generateFor.topic, syllabus_ids: [generateFor.syllabus_id] }}
          onClose={() => setGenerateFor(null)}
          onSaved={refresh}
        />
      )}
    </TeacherShell>
  )
}
