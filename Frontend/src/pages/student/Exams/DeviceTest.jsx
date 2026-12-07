import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import StudentLayout from '../../../components/StudentLayout.jsx';
import Icon from '../../../components/Icon.jsx';
import FaceVerificationCard from '../../../components/security/FaceVerificationCard.jsx';
import { CheckCard, Problem } from '../../../components/security/CheckCard.jsx';
import { useFaceVerification } from '../../../hooks/useFaceVerification.js';
import { useSpeechVerification } from '../../../hooks/useSpeechVerification.js';
import { useExamOverview } from '../../../hooks/useExamOverview.js';
import { useAuth } from '../../../context/AuthContext.jsx';
import { API_BASE_URL, ensureAccessToken } from '../../../services/api.js';
import { needsText } from '../../../utils/examTiming.js';
import { loadDeviceTest, saveDeviceTest } from '../../../utils/deviceTest.js';

// A rehearsal of the pre-exam security check that students can run any day.
// It needs no exam, and records nothing on the server.

const CHECKS = [
  { key: 'camera', label: 'Camera' },
  { key: 'mic', label: 'Microphone and speakers' },
  { key: 'fullscreen', label: 'Fullscreen' },
  { key: 'connection', label: 'Connection' },
  { key: 'browser', label: 'Browser' },
  { key: 'voice', label: 'Voice check' },
];
const CARD_STATE = { ok: 'done', problem: 'problem', running: 'waiting' };
const CARD_LABEL = { ok: 'Works', problem: 'Needs fixing', running: 'Testing' };
const primaryBtn = 'self-start h-10 px-md bg-primary text-on-primary rounded-lg font-bold hover:opacity-90 disabled:opacity-50';
const plainBtn = 'self-start h-10 px-md border border-outline-variant rounded-lg font-bold hover:bg-surface-container-low';

const currentMs = () => performance.now();
const deviceClock = () => Date.now();

function browserName() {
  const ua = navigator.userAgent;
  if (/Edg\//.test(ua)) return 'Edge';
  if (/OPR\//.test(ua)) return 'Opera';
  if (/Firefox\//.test(ua)) return 'Firefox';
  if (/Chrome\//.test(ua)) return 'Chrome';
  if (/Safari\//.test(ua)) return 'Safari';
  return 'This browser';
}
const hasSpeech = () => Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);

function checkBrowser() {
  if (!window.isSecureContext) {
    return { state: 'problem', problem: 'This page is not on a secure (https) address, so the browser will not allow the camera or microphone. Ask your school for the correct link.' };
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    return { state: 'problem', problem: `${browserName()} cannot use the camera and microphone here. Open this page in the latest Chrome or Edge.` };
  }
  return { state: 'ok', problem: null };
}

function deviceProblem(device, err) {
  if (/denied|NotAllowed/i.test(err)) {
    return `The browser is blocking the ${device}. Click the icon just left of the web address, set the ${device} to Allow, then try again. If it is still blocked, check the privacy settings of your computer.`;
  }
  if (/No Camera|NotFound/i.test(err)) return `No ${device} was found. Plug one in, or check that it is switched on, then try again.`;
  return `The ${device} would not start. Close other apps that may be using it, such as Zoom, Teams or Meet, then try again.`;
}

// Same face check as before an exam. Unmounting turns the camera off.
function CameraRun({ report }) {
  const face = useFaceVerification(true);
  const { verified, cameraReady, error, modelType, reset } = face;
  const [slow, setSlow] = useState(false);
  let problem = null;
  if (!cameraReady && error) problem = deviceProblem('camera', error);
  else if (modelType === 'none') problem = 'Your camera works, but the face check could not be downloaded. Your network may be blocking it. Try another network, or tell your teacher before the exam.';

  useEffect(() => {
    if (verified) report('camera', 'ok');
    else report('camera', problem ? 'problem' : 'running', problem);
  }, [report, verified, problem]);

  useEffect(() => {
    if (!cameraReady) return undefined;
    const id = setTimeout(() => setSlow(true), 25000);
    return () => clearTimeout(id);
  }, [cameraReady]);

  return (
    <>
      <FaceVerificationCard faceVerification={face} prohibitedObjects={[]} />
      {problem ? (
        <>
          <Problem>{problem}</Problem>
          <button type="button" onClick={reset} className={primaryBtn}>Try again</button>
        </>
      ) : (
        <p className="text-label-md text-on-surface-variant" role="status">
          {slow
            ? 'Taking a while? Put a light in front of you, not behind you, take off a cap, and sit about an arm’s length from the camera.'
            : 'Put your face inside the oval and hold still for a few seconds.'}
        </p>
      )}
    </>
  );
}

function CameraCheck({ result, report }) {
  const [on, setOn] = useState(false);
  if (result?.state === 'ok') {
    return (
      <>
        <p className="text-label-md text-on-surface">Your camera works and your face was found. The camera is off again.</p>
        <button type="button" onClick={() => { report('camera', 'running'); setOn(true); }} className={plainBtn}>Test again</button>
      </>
    );
  }
  return on ? (
    <>
      <CameraRun report={report} />
      <button type="button" onClick={() => { setOn(false); report('camera', null); }} className={plainBtn}>Turn the camera off</button>
    </>
  ) : (
    <>
      <p className="text-label-md text-on-surface-variant">This is the same face check you do before an exam. The picture stays on this device.</p>
      <button type="button" onClick={() => setOn(true)} className={primaryBtn}>Start the camera</button>
    </>
  );
}

const RECORD_MS = 4000;
const QUIET_PEAK = 0.04; // below this, only hiss reached the microphone

// Shows the level, records a few seconds and plays them back, which tests the
// speakers too. The recording stays in this browser tab.
function MicRun({ report }) {
  const [level, setLevel] = useState(0);
  const [ready, setReady] = useState(false);
  const [stage, setStage] = useState('idle'); // idle | recording | listen
  const [clip, setClip] = useState(null);
  const [failure, setFailure] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const streamRef = useRef(null);
  const recorderRef = useRef(null);
  const peakRef = useRef(0);

  useEffect(() => {
    let closed = false;
    let ctx = null;
    let timer = null;
    (async () => {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        if (closed) { stream.getTracks().forEach(t => t.stop()); return; }
        streamRef.current = stream;
        ctx = new (window.AudioContext || window.webkitAudioContext)();
        ctx.resume().catch(() => {});
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 2048;
        ctx.createMediaStreamSource(stream).connect(analyser);
        const samples = new Float32Array(analyser.fftSize);
        timer = setInterval(() => {
          analyser.getFloatTimeDomainData(samples);
          const peak = samples.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
          peakRef.current = Math.max(peakRef.current, peak);
          setLevel(peak);
        }, 60);
        setReady(true);
      } catch (err) {
        if (!closed) setFailure(deviceProblem('microphone', err?.name || ''));
      }
    })();
    return () => {
      closed = true;
      clearInterval(timer);
      const stream = streamRef.current;
      streamRef.current = null;
      if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
      stream?.getTracks().forEach(t => t.stop());
      ctx?.close().catch(() => {});
    };
  }, [attempt]);

  useEffect(() => () => { if (clip) URL.revokeObjectURL(clip); }, [clip]);
  useEffect(() => { report('mic', failure ? 'problem' : 'running', failure); }, [report, failure]);

  function record() {
    const chunks = [];
    const recorder = new MediaRecorder(streamRef.current);
    recorderRef.current = recorder;
    recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = () => {
      if (!streamRef.current) return; // the test was closed
      if (peakRef.current < QUIET_PEAK) {
        setStage('idle');
        setFailure('No sound reached the microphone. Check that it is not muted (some laptops and headsets have a mute key) and that the right microphone is chosen in your computer’s sound settings. Then record again.');
        return;
      }
      setClip(URL.createObjectURL(new Blob(chunks, { type: recorder.mimeType })));
      setStage('listen');
    };
    peakRef.current = 0;
    setFailure(null);
    setClip(null);
    setStage('recording');
    recorder.start();
    setTimeout(() => { if (recorder.state === 'recording') recorder.stop(); }, RECORD_MS);
  }

  if (!ready) {
    return failure ? (
      <>
        <Problem>{failure}</Problem>
        <button type="button" onClick={() => { setFailure(null); setAttempt(a => a + 1); }} className={primaryBtn}>Try again</button>
      </>
    ) : <p className="text-label-md text-on-surface-variant" role="status">Choose Allow if the browser asks about the microphone.</p>;
  }
  return (
    <>
      <div>
        <p className="text-label-sm text-on-surface-variant mb-xs">Speak, and this bar should move</p>
        <div className="h-3 rounded-full bg-surface-container-high overflow-hidden" aria-hidden="true">
          <div className="h-full bg-primary rounded-full" style={{ width: `${Math.min(100, Math.round(Math.sqrt(level) * 100))}%` }} />
        </div>
      </div>
      <Problem>{failure}</Problem>
      {stage === 'recording' && <p className="text-label-md text-primary font-bold" role="status">Recording for 4 seconds. Say your name.</p>}
      {stage === 'listen' && (
        <>
          <audio src={clip} controls autoPlay className="w-full" aria-label="Your recording" />
          <p className="text-label-md font-bold text-on-surface">Can you hear yourself?</p>
          <div className="flex flex-wrap gap-sm">
            <button type="button" onClick={() => report('mic', 'ok')} className={primaryBtn}>Yes, I can hear it</button>
            <button
              type="button"
              onClick={() => setFailure('Your microphone works, but the sound is not reaching you. Turn the volume up, check that your headphones or speakers are connected and chosen in your sound settings, then play it again.')}
              className={plainBtn}
            >
              No
            </button>
          </div>
        </>
      )}
      {stage !== 'recording' && (
        <button type="button" onClick={record} className={stage === 'listen' ? plainBtn : primaryBtn}>
          {stage === 'listen' || failure ? 'Record again' : 'Record 4 seconds'}
        </button>
      )}
    </>
  );
}

function MicCheck({ result, report }) {
  const [on, setOn] = useState(false);
  if (result?.state === 'ok') {
    return (
      <>
        <p className="text-label-md text-on-surface">You recorded and heard your own voice. The microphone is off again.</p>
        <button type="button" onClick={() => { report('mic', 'running'); setOn(true); }} className={plainBtn}>Test again</button>
      </>
    );
  }
  return on ? (
    <>
      <MicRun report={report} />
      <button type="button" onClick={() => { setOn(false); report('mic', null); }} className={plainBtn}>Turn the microphone off</button>
    </>
  ) : (
    <>
      <p className="text-label-md text-on-surface-variant">Record a few seconds and play them back. The recording stays on this device.</p>
      <button type="button" onClick={() => setOn(true)} className={primaryBtn}>Start the microphone</button>
    </>
  );
}

// Answer time of the exam server, and how far the device clock is off.
async function measureConnection() {
  const token = await ensureAccessToken();
  const times = [];
  let clockOff = null;
  for (let i = 0; i < 4; i += 1) {
    const t0 = currentMs();
    const res = await fetch(`${API_BASE_URL}/auth/me`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      credentials: 'include',
      cache: 'no-store',
      signal: AbortSignal.timeout(10000),
    });
    if (res.status >= 500) throw new Error('server');
    times.push(currentMs() - t0);
    const sent = res.headers.get('date');
    if (sent) clockOff = Math.round((deviceClock() - new Date(sent).getTime()) / 60000);
  }
  // The first request also opens the connection; judge by the other three.
  return { ms: Math.round(times.slice(1).sort((a, b) => a - b)[1]), clockOff };
}

function ConnectionCheck({ result, report }) {
  const [info, setInfo] = useState(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    measureConnection()
      .then(res => {
        if (cancelled) return;
        setInfo(res);
        if (res.ms > 2000) report('connection', 'problem', 'Your connection is very slow. Move closer to the Wi-Fi router, stop downloads and video, or use a cable or another network.');
        else report('connection', 'ok');
      })
      .catch(() => {
        if (cancelled) return;
        setInfo(null);
        report('connection', 'problem', navigator.onLine
          ? 'The exam server did not answer. Check that other websites open. If they do, try again in a minute.'
          : 'You are offline. Connect to the internet and check again.');
      });
    return () => { cancelled = true; };
  }, [report, attempt]);

  const recheck = useCallback(() => {
    report('connection', 'running');
    setAttempt(a => a + 1);
  }, [report]);
  useEffect(() => {
    window.addEventListener('online', recheck);
    window.addEventListener('offline', recheck);
    return () => {
      window.removeEventListener('online', recheck);
      window.removeEventListener('offline', recheck);
    };
  }, [recheck]);

  const busy = !result || result.state === 'running';
  return (
    <>
      {busy && <p className="text-label-md text-on-surface-variant" role="status">Contacting the exam server...</p>}
      {result?.state === 'ok' && info && (
        <p className="text-label-md text-on-surface">The exam server answers in {info.ms < 1000 ? `${info.ms} ms` : `${(info.ms / 1000).toFixed(1)} s`}.</p>
      )}
      <Problem>{result?.problem}</Problem>
      {!busy && info?.clockOff != null && Math.abs(info.clockOff) >= 2 && (
        <p className="text-label-md text-warning flex items-start gap-xs">
          <Icon name="schedule" className="text-[18px] shrink-0" />
          Your computer’s clock is {Math.abs(info.clockOff)} min {info.clockOff > 0 ? 'fast' : 'slow'}. Follow the countdown on your exam, not that clock.
        </p>
      )}
      {!busy && <button type="button" onClick={recheck} className={plainBtn}>Check again</button>}
    </>
  );
}

function FullscreenCheck({ result, report }) {
  async function run() {
    const el = document.documentElement;
    report('fullscreen', 'running');
    try {
      await (el.requestFullscreen ? el.requestFullscreen() : el.webkitRequestFullscreen());
      await new Promise(resolve => { setTimeout(resolve, 1500); });
      if (!document.fullscreenElement && !document.webkitFullscreenElement) throw new Error('refused');
      await (document.exitFullscreen ? document.exitFullscreen() : document.webkitExitFullscreen());
      report('fullscreen', 'ok');
    } catch {
      report('fullscreen', 'problem', 'Fullscreen did not open. Use Chrome or Edge on a computer, in a normal browser window and not inside another app, then try again.');
    }
  }
  return (
    <>
      <p className="text-label-md text-on-surface-variant">
        {result?.state === 'ok' ? 'Fullscreen works in this browser.' : 'The page fills the screen for a second, then goes back by itself.'}
      </p>
      <Problem>{result?.problem}</Problem>
      <button type="button" onClick={run} disabled={result?.state === 'running'} className={result?.state === 'ok' ? plainBtn : primaryBtn}>
        {result?.state === 'ok' || result?.state === 'problem' ? 'Test again' : 'Try fullscreen'}
      </button>
    </>
  );
}

function VoiceCheck({ report }) {
  const speech = useSpeechVerification();
  const { status, error, passed, reset, startVerification } = speech;
  const supported = hasSpeech();
  let problem = null;
  if (!supported) problem = `${browserName()} cannot do the voice check. Use Chrome or Edge for exams that need it.`;
  else if (status === 'failed') problem = error;

  useEffect(() => {
    if (passed) report('voice', 'ok');
    else if (problem) report('voice', 'problem', problem);
    else if (status === 'running') report('voice', 'running');
  }, [report, passed, problem, status]);
  useEffect(() => reset, [reset]); // stop listening when leaving the page

  return (
    <>
      <p className="text-label-md text-on-surface-variant">{passed ? 'Your voice was understood.' : 'You read one short sentence aloud.'}</p>
      {speech.expectedSentence && !passed && (
        <p className="bg-surface-container p-sm rounded-lg text-on-surface text-center">&ldquo;{speech.expectedSentence}&rdquo;</p>
      )}
      {speech.recognizedSentence && !passed && (
        <p className="text-label-md text-on-surface-variant">We heard: &ldquo;{speech.recognizedSentence}&rdquo; ({speech.similarity}% match, 90% needed)</p>
      )}
      <Problem>{problem}</Problem>
      {status === 'running' && <p className="text-label-md text-primary font-bold" role="status">Listening. Read the sentence now.</p>}
      {supported && status !== 'running' && (
        <button type="button" onClick={() => { reset(); startVerification(); }} className={passed ? plainBtn : primaryBtn}>
          {status === 'idle' ? 'Start the voice check' : 'Try again'}
        </button>
      )}
    </>
  );
}

function headline(ready, broken, okCount, total) {
  if (ready) return 'You are ready';
  if (broken.length) return broken.length === 1 ? 'Fix this before your exam' : `Fix these ${broken.length} before your exam`;
  return `${okCount} of ${total} checked`;
}

export default function DeviceTest() {
  const { user } = useAuth();
  const { exams } = useExamOverview();
  const [last] = useState(() => loadDeviceTest(user?.id));
  const [results, setResults] = useState(() => ({ browser: checkBrowser() }));

  // state: ok | problem | running, or null to forget the result
  const report = useCallback((key, state, problem = null) => {
    setResults(r => (r[key]?.state === state && r[key]?.problem === problem ? r : { ...r, [key]: state ? { state, problem } : undefined }));
  }, []);

  const coming = (exams || []).filter(e => ['in_progress', 'open', 'upcoming'].includes(e.state));
  const next = coming[0];
  const voiceNeeded = coming.some(e => e.needs?.includes('voice'));
  const counted = CHECKS.filter(c => c.key !== 'voice' || voiceNeeded);
  const okCount = counted.filter(c => results[c.key]?.state === 'ok').length;
  const broken = counted.filter(c => results[c.key]?.state === 'problem');
  const ready = okCount === counted.length;
  const brokenNames = broken.map(c => c.label.toLowerCase()).join(', ');
  const tried = ['camera', 'mic', 'fullscreen'].some(k => ['ok', 'problem'].includes(results[k]?.state));

  useEffect(() => {
    if (tried && user?.id) saveDeviceTest(user.id, ready, brokenNames);
  }, [tried, ready, brokenNames, user?.id]);

  const card = (key) => ({ state: CARD_STATE[results[key]?.state] || 'idle', label: CARD_LABEL[results[key]?.state] });

  return (
    <StudentLayout title="Device Test">
      <div className="max-w-6xl mx-auto p-gutter">
        <Link to="/student/exams" className="text-label-md text-secondary font-bold hover:underline inline-flex items-center gap-xs mb-md">
          <Icon name="arrow_back" className="text-base" /> My Exams
        </Link>
        <header className="mb-lg max-w-3xl">
          <h1 className="text-headline-lg font-bold text-primary">Test your camera, microphone and browser</h1>
          <p className="text-on-surface-variant mt-xs">
            Run this on the computer you will use for the exam, a day or more before. It is only a practice, and your teacher does not see it.
          </p>
          {last && (
            <p className="text-label-md text-on-surface-variant mt-xs">
              Last tested on this device on {new Date(last.at).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}.
              {last.ready ? ' Everything worked.' : last.problems ? ` Needed fixing: ${last.problems}.` : ' The test was not finished.'}
            </p>
          )}
        </header>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-md items-start">
          <div className="lg:col-span-2 grid grid-cols-1 md:grid-cols-2 gap-md">
            <CheckCard icon="videocam" title="Camera" {...card('camera')} className="md:col-span-2">
              <CameraCheck result={results.camera} report={report} />
            </CheckCard>
            <CheckCard icon="mic" title="Microphone and speakers" {...card('mic')} className="md:col-span-2">
              <MicCheck result={results.mic} report={report} />
            </CheckCard>
            <CheckCard icon="fullscreen" title="Fullscreen" {...card('fullscreen')}>
              <FullscreenCheck result={results.fullscreen} report={report} />
            </CheckCard>
            <CheckCard icon="wifi" title="Connection" {...card('connection')}>
              <ConnectionCheck result={results.connection} report={report} />
            </CheckCard>
            <CheckCard icon="language" title="Browser" {...card('browser')}>
              {results.browser.state === 'ok' && <p className="text-label-md text-on-surface">{browserName()} can use your camera and microphone for exams.</p>}
              <Problem>{results.browser.problem}</Problem>
            </CheckCard>
            <CheckCard icon="record_voice_over" title="Voice check" {...card('voice')}>
              {exams && !voiceNeeded && <p className="text-label-md text-on-surface-variant">Only some exams ask for this. None of yours does right now.</p>}
              <VoiceCheck report={report} />
            </CheckCard>
          </div>

          <aside className="bg-surface-container-lowest p-md rounded-xl border border-outline-variant space-y-md lg:sticky lg:top-24">
            <div role="status" aria-live="polite">
              <h2 className="text-headline-sm font-bold text-on-surface">{headline(ready, broken, okCount, counted.length)}</h2>
              {ready && <p className="text-label-md text-on-surface-variant mt-xs">Everything your exams need works on this device.</p>}
            </div>
            <ul className="space-y-xs">
              {counted.map(c => {
                const st = results[c.key]?.state;
                return (
                  <li key={c.key} className="flex items-center gap-sm">
                    <Icon
                      name={st === 'ok' ? 'check_circle' : st === 'problem' ? 'error' : 'radio_button_unchecked'}
                      className={st === 'ok' ? 'text-on-tertiary-container' : st === 'problem' ? 'text-error' : 'text-on-surface-variant'}
                      fill={st === 'ok'}
                    />
                    <span className={st ? 'text-on-surface' : 'text-on-surface-variant'}>{c.label}</span>
                    <span className="sr-only">{CARD_LABEL[st] || 'Not tested'}</span>
                  </li>
                );
              })}
            </ul>
            {broken.length > 0 && <p className="text-label-md text-on-surface-variant">If you cannot fix it, tell your teacher before the exam day.</p>}
            {next && (
              <p className="text-label-md text-on-surface-variant border-t border-outline-variant pt-sm">
                Your next exam, <span className="font-bold text-on-surface">{next.title}</span>, {next.needs?.length ? `uses: ${needsText(next.needs)}.` : 'does not use the camera or microphone.'}
              </p>
            )}
          </aside>
        </div>
      </div>
    </StudentLayout>
  );
}
