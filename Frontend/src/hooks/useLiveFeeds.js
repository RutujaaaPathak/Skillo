import { useCallback, useEffect, useRef, useState } from 'react'
import { makeCandidateQueue, openLiveSocket } from '../services/liveMedia.js'

const CONNECT_TIMEOUT_MS = 20000

/**
 * The teacher's side of the live room: which students' exam pages are
 * connected, and live camera and sound from the ones being watched.
 *
 * feeds[studentId] = { state: 'connecting' | 'live' | 'unavailable' | 'offline' | 'failed', stream, reason, audio }
 */
export default function useLiveFeeds(examId) {
  const [online, setOnline] = useState(() => new Set())
  const [socketState, setSocketState] = useState('connecting')
  const [feeds, setFeeds] = useState({})
  const socketRef = useRef(null)
  const peersRef = useRef(new Map()) // studentId -> { pc, queue }
  const wantedRef = useRef(new Set()) // students the teacher is watching (re-asked after a reload)

  const setFeed = useCallback((sid, patch) => {
    setFeeds(prev => (patch === null
      ? Object.fromEntries(Object.entries(prev).filter(([k]) => String(k) !== String(sid)))
      : { ...prev, [sid]: { ...(prev[sid] || {}), ...patch } }))
  }, [])

  const closePeer = useCallback((sid) => {
    const peer = peersRef.current.get(sid)
    if (!peer) return
    peersRef.current.delete(sid)
    try { peer.pc.close() } catch { /* already closed */ }
  }, [])

  useEffect(() => {
    if (!examId) return
    const peers = peersRef.current
    const wanted = wantedRef.current

    async function onOffer(msg) {
      const sid = msg.student_id
      closePeer(sid)
      const pc = new RTCPeerConnection({ iceServers: msg.ice_servers })
      const queue = makeCandidateQueue(pc)
      peers.set(sid, { pc, queue })
      const stream = new MediaStream()
      pc.ontrack = (e) => {
        stream.addTrack(e.track)
        setFeed(sid, { stream, audio: stream.getAudioTracks().length > 0, video: stream.getVideoTracks().length > 0 })
      }
      pc.onicecandidate = (e) => { if (e.candidate) socketRef.current?.send({ type: 'ice', student_id: sid, candidate: e.candidate.toJSON() }) }
      const fail = () => {
        if (peers.get(sid)?.pc !== pc) return // stopped, or asked again
        closePeer(sid)
        socketRef.current?.send({ type: 'stop', student_id: sid }) // their page must not say it is being watched
        setFeed(sid, { state: 'failed', stream: null })
      }
      pc.onconnectionstatechange = () => {
        if (pc.connectionState === 'connected') setFeed(sid, { state: 'live' })
        if (pc.connectionState === 'failed') fail()
      }
      // With no route at all the browser never reports a failure.
      setTimeout(() => { if (['new', 'connecting'].includes(pc.connectionState)) fail() }, CONNECT_TIMEOUT_MS)
      await pc.setRemoteDescription(msg.sdp)
      await queue.flush()
      const answer = await pc.createAnswer()
      await pc.setLocalDescription(answer)
      socketRef.current?.send({ type: 'answer', student_id: sid, sdp: { type: pc.localDescription.type, sdp: pc.localDescription.sdp } })
    }

    const socket = openLiveSocket({ exam_id: examId }, {
      onMessage: async (msg) => {
        const sid = msg.student_id
        try {
          if (msg.type === 'hello') {
            setOnline(new Set(msg.online))
            setSocketState('connected')
            msg.online.filter(id => wantedRef.current.has(id)).forEach(id => {
              setFeed(id, { state: 'connecting', stream: null })
              socketRef.current?.send({ type: 'watch', student_id: id })
            })
          }
          else if (msg.type === 'online') {
            setOnline(prev => new Set(prev).add(sid))
            if (wantedRef.current.has(sid)) { // their page reloaded: ask again
              setFeed(sid, { state: 'connecting', stream: null })
              socketRef.current?.send({ type: 'watch', student_id: sid })
            }
          }
          else if (msg.type === 'offline') {
            setOnline(prev => { const next = new Set(prev); next.delete(sid); return next })
            closePeer(sid)
            setFeeds(prev => (prev[sid] ? { ...prev, [sid]: { ...prev[sid], state: 'offline', stream: null } } : prev))
          }
          else if (msg.type === 'offer') await onOffer(msg)
          else if (msg.type === 'ice') await peers.get(sid)?.queue.add(msg.candidate)
          else if (msg.type === 'unavailable') { closePeer(sid); setFeed(sid, { state: 'unavailable', reason: msg.reason, stream: null }) }
          else if (msg.type === 'error') setSocketState('error')
        } catch (err) {
          console.error('Live camera failed:', err)
          closePeer(sid)
          setFeed(sid, { state: 'failed', stream: null })
        }
      },
      onState: (state) => { if (state !== 'connecting') setSocketState(state) },
    })
    socketRef.current = socket

    return () => {
      socket.close()
      socketRef.current = null
      peers.forEach(({ pc }) => { try { pc.close() } catch { /* already closed */ } })
      peers.clear()
      wanted.clear()
      setFeeds({})
      setOnline(new Set())
    }
  }, [examId, closePeer, setFeed])

  const watch = useCallback((sid) => {
    wantedRef.current.add(sid)
    setFeed(sid, { state: 'connecting', stream: null, reason: null })
    socketRef.current?.send({ type: 'watch', student_id: sid })
  }, [setFeed])

  const stop = useCallback((sid) => {
    wantedRef.current.delete(sid)
    socketRef.current?.send({ type: 'stop', student_id: sid })
    closePeer(sid)
    setFeed(sid, null)
  }, [closePeer, setFeed])

  return { online, socketState, feeds, watch, stop }
}
