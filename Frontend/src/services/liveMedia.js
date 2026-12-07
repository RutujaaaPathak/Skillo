// Live camera and sound from a student's exam page to the teacher's live
// room. Media goes browser to browser (WebRTC), or through a relay if their
// networks block that; the server's WebSocket only passes the setup messages.
// See Backend/app/routes/live_media.py.
import { API_BASE_URL, ensureAccessToken } from './api.js'

function socketUrl() {
  const base = /^https?:\/\//.test(API_BASE_URL)
    ? API_BASE_URL
    : `${window.location.origin}${API_BASE_URL.startsWith('/') ? '' : '/'}${API_BASE_URL}`
  return `${base.replace(/^http/, 'ws').replace(/\/$/, '')}/live/ws`
}

/**
 * A socket that signs in with `auth` (plus the access token), reconnects
 * after a drop, and hands every message to `onMessage`. Returns { send, close }.
 */
export function openLiveSocket(auth, { onMessage, onState }) {
  let ws = null
  let closed = false
  let retry = null
  let delay = 2000

  async function connect() {
    if (closed) return
    const token = await ensureAccessToken()
    if (closed) return
    if (!token) { onState?.('signed_out'); return }
    ws = new WebSocket(socketUrl())
    ws.onopen = () => { delay = 2000; ws.send(JSON.stringify({ type: 'auth', token, ...auth })) }
    ws.onmessage = (e) => {
      let msg
      try { msg = JSON.parse(e.data) } catch { return }
      if (msg?.type === 'replaced') closed = true // this paper was opened again elsewhere
      onMessage(msg)
    }
    ws.onclose = (e) => {
      onState?.('disconnected')
      // 4401/4403: not allowed (signed out, not your exam, paper closed): don't retry.
      if (closed || e.code === 4401 || e.code === 4403 || e.code === 4409) return
      retry = setTimeout(connect, delay)
      delay = Math.min(delay * 2, 30000)
    }
    onState?.('connecting')
  }
  connect()

  return {
    send(msg) { if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg)) },
    close() { closed = true; clearTimeout(retry); try { ws?.close() } catch { /* already closed */ } },
  }
}

// ICE candidates can arrive before the other side's description is set.
export function makeCandidateQueue(pc) {
  const pending = []
  return {
    async add(candidate) {
      if (!candidate) return
      if (pc.remoteDescription) { try { await pc.addIceCandidate(candidate) } catch { /* stale route */ } }
      else pending.push(candidate)
    },
    async flush() {
      while (pending.length) { try { await pc.addIceCandidate(pending.shift()) } catch { /* stale route */ } }
    },
  }
}
