import { useEffect, useRef, useState } from 'react'
import { Icon } from '../../../components/TeacherShell.jsx'
import { teacherProctorService } from '../../../services/teacherProctorService.js'

const STATE_TEXT = {
  connecting: 'Connecting...',
  unavailable: 'Camera and microphone are off for this exam',
  offline: 'Their exam page is closed',
  failed: 'Could not connect. Try again.',
}

function FeedVideo({ stream, muted, sid, className }) {
  const ref = useRef(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    if (el.srcObject !== stream) el.srcObject = stream || null
    if (stream) el.play?.().catch(() => { /* starts when the teacher interacts */ })
  }, [stream])
  useEffect(() => { if (ref.current) ref.current.muted = muted }, [muted])
  return <video ref={ref} data-feed={sid} autoPlay playsInline muted={muted} className={className} />
}

// The current picture of a feed, as a JPEG data URL (at most 960 px wide).
function grab(sid) {
  const video = [...document.querySelectorAll(`video[data-feed="${sid}"]`)].find(v => v.videoWidth)
  if (!video) return null
  const scale = Math.min(1, 960 / video.videoWidth)
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(video.videoWidth * scale)
  canvas.height = Math.round(video.videoHeight * scale)
  canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height)
  return canvas.toDataURL('image/jpeg', 0.85)
}

/**
 * Live camera and sound from the students the teacher chooses by name. There
 * is no "watch everyone": a whole class at once is more than most internet
 * connections can carry. One student is heard at a time; any picture can be
 * saved as a snapshot, which is kept with that student's alerts.
 */
export default function LiveCameras({ examId, students, feeds, online, socketState, watch, stop, onSaved, onNotice, onError }) {
  const [listening, setListening] = useState(null)
  const [enlarged, setEnlarged] = useState(null)
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)

  const writing = students.filter(s => s.state === 'writing')
  const byId = Object.fromEntries(students.map(s => [s.student_id, s]))
  const watched = Object.keys(feeds).map(Number).filter(id => byId[id])
  const choices = writing.filter(s => online.has(s.student_id) || feeds[s.student_id])
  const big = enlarged != null ? feeds[enlarged] : null

  async function snapshot(sid) {
    const image = grab(sid)
    if (!image) { onError('There is no picture to save yet.'); return }
    setSaving(true)
    try {
      await teacherProctorService.saveSnapshot(examId, sid, image, note.trim() || null)
      setNote('')
      onNotice(`Snapshot saved with ${byId[sid]?.name || 'the student'}'s alerts.`)
      onSaved()
    } catch (err) {
      onError(err?.message || 'The snapshot could not be saved.')
    } finally {
      setSaving(false)
    }
  }

  function stopWatching(sid) {
    if (listening === sid) setListening(null)
    if (enlarged === sid) setEnlarged(null)
    stop(sid)
  }

  return (
    <section className="card p-md mb-lg" aria-labelledby="live-cameras">
      <div className="flex flex-wrap items-center justify-between gap-sm mb-sm">
        <div>
          <h2 id="live-cameras" className="text-xl font-bold text-primary">Live cameras</h2>
          <p className="text-xs text-on-surface-variant">
            {socketState === 'connected'
              ? `${writing.filter(s => online.has(s.student_id)).length} of ${writing.length} writing students have their camera connected. Students see a notice while you watch.`
              : socketState === 'error' || socketState === 'signed_out' ? 'Live cameras are not available. Reload the page.' : 'Connecting to live cameras...'}
          </p>
        </div>
        {watched.length > 1 && (
          <button type="button" onClick={() => watched.forEach(stopWatching)} className="px-md py-sm border border-outline-variant rounded-lg text-sm font-bold text-on-surface-variant hover:bg-surface-container-high">Stop all</button>
        )}
      </div>

      {choices.length > 0 && (
        <ul className="flex flex-wrap gap-xs mb-md max-h-40 overflow-y-auto p-1" aria-label="Choose whose camera to watch">
          {choices.map(s => {
            const on = Boolean(feeds[s.student_id])
            return (
              <li key={s.student_id}>
                <button type="button" aria-pressed={on} onClick={() => (on ? stopWatching(s.student_id) : watch(s.student_id))}
                  className={`px-sm py-xs rounded-lg border text-sm flex items-center gap-xs ${on ? 'bg-primary text-on-primary border-primary font-bold' : 'border-outline-variant text-on-surface hover:bg-surface-container-high'}`}>
                  <Icon className="text-base">{on ? 'videocam' : 'videocam_off'}</Icon>{s.name}
                  {s.open_alerts > 0 && <span className={`flex items-center font-bold ${on ? '' : 'text-error'}`} title="Alerts"><Icon className="text-sm">flag</Icon>{s.open_alerts}</span>}
                </button>
              </li>
            )
          })}
        </ul>
      )}

      {watched.length === 0 ? (
        choices.length > 0 && <p className="text-sm text-on-surface-variant">Click a student's name to see their camera. Click it again to stop.</p>
      ) : (
        <ul className="grid sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4 gap-md">
          {watched.map(sid => {
            const feed = feeds[sid]
            const s = byId[sid]
            const live = feed.state === 'live' && feed.stream
            return (
              <li key={sid} className="rounded-xl border border-outline-variant overflow-hidden bg-surface-container-low">
                <div className="relative aspect-video bg-black">
                  {live ? (
                    <FeedVideo stream={feed.stream} sid={sid} muted={listening !== sid || enlarged === sid} className="w-full h-full object-cover" />
                  ) : (
                    <div className="absolute inset-0 grid place-items-center p-sm text-center text-white/80 text-sm">{feed.reason || STATE_TEXT[feed.state] || ''}</div>
                  )}
                  {listening === sid && live && (
                    <span className="absolute top-2 left-2 flex items-center gap-1 rounded-full bg-black/60 text-white text-xs px-2 py-0.5"><Icon className="text-sm">volume_up</Icon>Listening</span>
                  )}
                </div>
                <div className="p-sm flex items-center justify-between gap-sm">
                  <div className="min-w-0">
                    <p className="text-sm font-bold text-primary truncate">{s.name}</p>
                    {s.open_alerts > 0 && <p className="text-xs font-bold text-error">{s.open_alerts} alert{s.open_alerts === 1 ? '' : 's'}</p>}
                  </div>
                  <div className="flex items-center gap-xs shrink-0">
                    {live && feed.audio && (
                      <button type="button" onClick={() => setListening(listening === sid ? null : sid)} aria-pressed={listening === sid}
                        aria-label={listening === sid ? `Stop listening to ${s.name}` : `Listen to ${s.name}`}
                        className={`p-1.5 rounded-md ${listening === sid ? 'bg-secondary-container text-primary' : 'text-on-surface-variant hover:bg-surface-container-high'}`}>
                        <Icon className="text-lg">{listening === sid ? 'volume_up' : 'volume_off'}</Icon>
                      </button>
                    )}
                    {live && (
                      <>
                        <button type="button" onClick={() => snapshot(sid)} disabled={saving} aria-label={`Save a snapshot of ${s.name}`} className="p-1.5 rounded-md text-on-surface-variant hover:bg-surface-container-high"><Icon className="text-lg">photo_camera</Icon></button>
                        <button type="button" onClick={() => setEnlarged(sid)} aria-label={`Enlarge ${s.name}'s camera`} className="p-1.5 rounded-md text-on-surface-variant hover:bg-surface-container-high"><Icon className="text-lg">open_in_full</Icon></button>
                      </>
                    )}
                    {!live && feed.state !== 'connecting' && online.has(sid) && (
                      <button type="button" onClick={() => watch(sid)} className="text-xs font-bold text-secondary hover:underline px-xs">Try again</button>
                    )}
                    <button type="button" onClick={() => stopWatching(sid)} aria-label={`Stop watching ${s.name}`} className="p-1.5 rounded-md text-on-surface-variant hover:bg-surface-container-high"><Icon className="text-lg">close</Icon></button>
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      )}

      {big && (
        <div className="fixed inset-0 z-50 bg-black/70 grid place-items-center p-md" role="dialog" aria-modal="true" aria-label={`${byId[enlarged]?.name}'s live camera`} onClick={() => setEnlarged(null)}>
          <div className="card p-md w-full max-w-4xl" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between gap-md mb-sm">
              <p className="font-bold text-primary">{byId[enlarged]?.name}: live camera</p>
              <button type="button" onClick={() => setEnlarged(null)} autoFocus aria-label="Close" className="p-1 rounded-md text-on-surface-variant hover:bg-surface-container-high"><Icon>close</Icon></button>
            </div>
            <div className="aspect-video bg-black rounded-lg overflow-hidden">
              {big.state === 'live' && big.stream
                ? <FeedVideo stream={big.stream} sid={enlarged} muted={listening !== enlarged} className="w-full h-full object-contain" />
                : <div className="h-full grid place-items-center text-white/80">{big.reason || STATE_TEXT[big.state]}</div>}
            </div>
            <div className="flex flex-wrap items-center gap-sm mt-sm">
              {big.audio && (
                <button type="button" onClick={() => setListening(listening === enlarged ? null : enlarged)} aria-pressed={listening === enlarged}
                  className="px-md py-sm border border-outline-variant rounded-lg text-sm font-bold text-on-surface-variant hover:bg-surface-container-high flex items-center gap-xs">
                  <Icon className="text-base">{listening === enlarged ? 'volume_up' : 'volume_off'}</Icon>{listening === enlarged ? 'Mute' : 'Listen'}
                </button>
              )}
              <input value={note} onChange={e => setNote(e.target.value)} maxLength={500} placeholder="Note for the snapshot (optional), e.g. Phone on the desk"
                aria-label="Note for the snapshot" className="input text-sm flex-1 min-w-48" />
              <button type="button" onClick={() => snapshot(enlarged)} disabled={saving || big.state !== 'live'} className="btn-primary px-md py-sm text-sm flex items-center gap-xs disabled:opacity-50">
                <Icon className="text-base">photo_camera</Icon>{saving ? 'Saving...' : 'Save snapshot'}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  )
}
