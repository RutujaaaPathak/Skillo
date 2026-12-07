import { api } from './api.js'

const BUFFER_KEY = 'proctor_event_buffer'
const MAX_RETRY_AGE = 30 * 60 * 1000
const MAX_BATCH = 100

function loadBuffer() {
  try {
    return JSON.parse(localStorage.getItem(BUFFER_KEY) || '[]')
  } catch { return [] }
}

function saveBuffer(buf) {
  try {
    localStorage.setItem(BUFFER_KEY, JSON.stringify(buf))
  } catch {
    // Storage full (screenshots are large): keep the newest events.
    try { localStorage.setItem(BUFFER_KEY, JSON.stringify(buf.slice(-20))) } catch { /* give up */ }
  }
}

function newId() {
  return (crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`)
}

// Only one upload at a time. Two overlapping flushes used to send the same
// events twice, and each copy was counted again in the student's risk.
let inFlight = null

async function flushOnce() {
  const now = Date.now()
  const valid = loadBuffer().filter(e => now - e.queued_at < MAX_RETRY_AGE)
  saveBuffer(valid)
  if (valid.length === 0) return 0

  const batch = valid.slice(0, MAX_BATCH)
  const sentIds = new Set(batch.map(e => e.client_id))
  const payload = batch.map(e => {
    const event = { ...e }
    delete event.client_id
    delete event.queued_at
    return event
  })

  try {
    const res = await api.post('/proctor/events/batch', payload)
    // Remove only what was sent: events queued during the upload stay.
    saveBuffer(loadBuffer().filter(e => !sentIds.has(e.client_id)))
    return res?.synced || 0
  } catch (err) {
    // A 4xx (other than auth or rate limit) will fail the same way forever:
    // drop that batch instead of retrying it every few seconds.
    const s = err?.status
    if (s && s >= 400 && s < 500 && s !== 401 && s !== 408 && s !== 429) {
      saveBuffer(loadBuffer().filter(e => !sentIds.has(e.client_id)))
    }
    return 0
  }
}

export const proctorBufferService = {
  queue(event) {
    const buffer = loadBuffer()
    buffer.push({ ...event, client_id: newId(), queued_at: Date.now() })
    saveBuffer(buffer)
    return buffer.length
  },

  async flush() {
    if (inFlight) return inFlight.then(() => 0)
    inFlight = flushOnce().finally(() => { inFlight = null })
    return inFlight
  },

  getBufferSize() {
    return loadBuffer().length
  },

  clear() {
    saveBuffer([])
  },
}
