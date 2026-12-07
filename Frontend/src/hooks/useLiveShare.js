import { useEffect, useState } from 'react'
import { makeCandidateQueue, openLiveSocket } from '../services/liveMedia.js'

// Enough to see a face, a desk and a phone. Without a limit the browser uses up
// to several times this, from the student's internet and through the relay.
const MAX_HEIGHT = 480
function limits(track) {
  if (track.kind === 'audio') return { maxBitrate: 32_000 }
  const height = track.getSettings().height || MAX_HEIGHT
  return { maxBitrate: 400_000, maxFramerate: 15, scaleResolutionDownBy: Math.max(1, height / MAX_HEIGHT) }
}

/**
 * The student's side of the live room: when the teacher asks to watch, send
 * the exam's own camera and microphone stream (already open for proctoring)
 * straight to the teacher's browser. Returns what is being shared right now,
 * so the exam screen can tell the student.
 */
export default function useLiveShare({ sessionToken, streamRef, enabled }) {
  const [sharing, setSharing] = useState({ watchers: 0, video: false, audio: false })

  useEffect(() => {
    if (!enabled || !sessionToken) return
    const peers = new Map() // watcher id -> { pc, queue }
    let socket = null

    const update = () => {
      const stream = streamRef.current
      setSharing({
        watchers: peers.size,
        video: peers.size > 0 && !!stream?.getVideoTracks().some(t => t.readyState === 'live'),
        audio: peers.size > 0 && !!stream?.getAudioTracks().some(t => t.readyState === 'live'),
      })
    }
    const drop = (watcher) => {
      const peer = peers.get(watcher)
      if (!peer) return
      peers.delete(watcher)
      try { peer.pc.close() } catch { /* already closed */ }
      update()
    }

    // The camera may still be starting when the teacher asks.
    const waitForStream = async () => {
      for (let i = 0; i < 20; i++) {
        const s = streamRef.current
        if (s && s.getTracks().some(t => t.readyState === 'live')) return s
        await new Promise(r => setTimeout(r, 250))
      }
      return null
    }

    async function share(watcher, iceServers) {
      drop(watcher) // asked again: start over with the current camera
      const stream = await waitForStream()
      if (!stream) {
        socket.send({ type: 'unavailable', watcher, reason: 'The camera and microphone are not on for this exam.' })
        return
      }
      const pc = new RTCPeerConnection({ iceServers })
      const queue = makeCandidateQueue(pc)
      peers.set(watcher, { pc, queue })
      stream.getTracks().filter(t => t.readyState === 'live').forEach(t => {
        pc.addTransceiver(t, { direction: 'sendonly', streams: [stream], sendEncodings: [limits(t)] })
      })
      pc.onicecandidate = (e) => { if (e.candidate) socket.send({ type: 'ice', watcher, candidate: e.candidate.toJSON() }) }
      pc.onconnectionstatechange = () => {
        if (['failed', 'closed'].includes(pc.connectionState)) drop(watcher)
      }
      const offer = await pc.createOffer()
      await pc.setLocalDescription(offer)
      socket.send({ type: 'offer', watcher, sdp: { type: pc.localDescription.type, sdp: pc.localDescription.sdp } })
      update()
    }

    socket = openLiveSocket({ session_token: sessionToken }, {
      onMessage: async (msg) => {
        const peer = peers.get(msg.watcher)
        try {
          if (msg.type === 'watch') await share(msg.watcher, msg.ice_servers)
          else if (msg.type === 'answer' && peer) { await peer.pc.setRemoteDescription(msg.sdp); await peer.queue.flush() }
          else if (msg.type === 'ice' && peer) await peer.queue.add(msg.candidate)
          else if (msg.type === 'stop') drop(msg.watcher)
        } catch (err) {
          console.error('Live camera sharing failed:', err)
          drop(msg.watcher)
        }
      },
    })

    return () => {
      socket.close()
      peers.forEach(({ pc }) => { try { pc.close() } catch { /* already closed */ } })
      peers.clear()
    }
  }, [enabled, sessionToken, streamRef])

  return sharing
}
