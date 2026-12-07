import { useEffect, useState } from 'react';
import Icon from '../Icon.jsx';
import FaceVerificationCard from './FaceVerificationCard.jsx';
import { CheckCard, Problem } from './CheckCard.jsx';
import { useSecurityMonitor } from '../../hooks/useSecurityMonitor.js';
import { securityService } from '../../services/securityService.js';

// Pre-exam security check. Which checks appear comes from the exam's
// settings (camera, microphone, voice, fullscreen), fetched from the server,
// so a student is never asked for hardware the exam does not use.
export default function SecurityDashboard({ onComplete }) {
  const [examId] = useState(() => localStorage.getItem('active_exam_id'));
  const [required, setRequired] = useState(null);
  const [loadError, setLoadError] = useState(examId ? null : 'No exam selected. Go back to your exam list and open the exam again.');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!examId) return;
    let cancelled = false;
    securityService.getRequirements(examId)
      .then(res => { if (!cancelled) { setRequired(res.checks || []); setLoadError(null); } })
      .catch(err => { if (!cancelled) setLoadError(err?.message || 'Could not load the checks for this exam.'); });
    return () => { cancelled = true; };
  }, [examId, attempt]);

  if (loadError) {
    return (
      <div className="max-w-xl mx-auto text-center space-y-md py-xl">
        <Icon name="error_outline" className="text-error text-[48px]" />
        <h1 className="text-headline-md font-bold text-primary">Security check unavailable</h1>
        <p className="text-on-surface-variant">{loadError}</p>
        {examId && (
          <button onClick={() => { setLoadError(null); setAttempt(a => a + 1); }} className="h-11 px-lg bg-primary text-on-primary rounded-lg font-bold">
            Try again
          </button>
        )}
      </div>
    );
  }
  if (!required) {
    return <p className="text-center text-on-surface-variant py-xl" role="status">Loading the checks for this exam...</p>;
  }
  return <Checks required={required} onComplete={onComplete} />;
}

function stateOf(check) {
  if (!check) return 'waiting';
  if (check.ok) return 'done';
  return check.error ? 'problem' : 'waiting';
}

function Checks({ required, onComplete }) {
  const monitor = useSecurityMonitor({ onProceed: onComplete, required });
  const { needs, checks, face, speech, noise, hardware, screen } = monitor;
  const byKey = Object.fromEntries(checks.map(c => [c.key, c]));
  const nextCheck = checks.find(c => !c.ok);

  const nextHint = (() => {
    if (!nextCheck) return 'All checks are done. You can enter the exam.';
    if (nextCheck.error) return nextCheck.error;
    switch (nextCheck.key) {
      case 'face': return 'Look at the camera with your face inside the oval and hold still.';
      case 'speech': return needs.face && !face.verified ? 'The voice check starts after the face check.' : 'Press "Start voice check" and read the sentence aloud.';
      case 'hardware': return 'Checking your camera, microphone and connection...';
      case 'noise': return needs.face && !face.verified ? 'Background noise is checked after the face check.' : 'Listening for background noise. Keep the room quiet.';
      case 'screen': return 'Press "Enter fullscreen". The exam runs in fullscreen.';
      default: return '';
    }
  })();

  const noiseTone = noise.classification === 'Quiet' || noise.classification === 'Normal' ? 'text-on-tertiary-container'
    : noise.classification === 'Noisy' ? 'text-warning' : noise.classification === 'Very Noisy' ? 'text-error' : 'text-on-surface-variant';

  return (
    <div className="max-w-6xl mx-auto pb-xl">
      <header className="mb-lg">
        <h1 className="text-headline-lg font-bold text-on-surface">Security check</h1>
        <p className="text-on-surface-variant mt-xs">
          This exam needs {checks.length} check{checks.length === 1 ? '' : 's'}. {monitor.doneCount} of {checks.length} done.
        </p>
        <div className="mt-sm h-2 rounded-full bg-surface-container-high overflow-hidden" aria-hidden="true">
          <div className="h-full bg-primary transition-all" style={{ width: `${checks.length ? (monitor.doneCount / checks.length) * 100 : 0}%` }} />
        </div>
      </header>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-md items-start">
        <div className="lg:col-span-2 grid grid-cols-1 md:grid-cols-2 gap-md">
          {needs.face && (
            <CheckCard icon="face" title="Face check" state={stateOf(byKey.face)} className="md:col-span-2">
              <FaceVerificationCard faceVerification={face} prohibitedObjects={monitor.prohibitedObjects} />
              <Problem>{byKey.face?.error}</Problem>
              {face.status === 'failed' && !face.cameraReady && (
                <button onClick={face.reset} className="self-start h-10 px-md border border-outline-variant rounded-lg font-bold hover:bg-surface-container-low">
                  Try the camera again
                </button>
              )}
              {monitor.objModelError && (
                <p className="text-label-sm text-on-surface-variant">Object detection could not load; the face check still works.</p>
              )}
            </CheckCard>
          )}

          {needs.speech && (
            <CheckCard icon="mic" title="Voice check" state={stateOf(byKey.speech)}>
              {speech.expectedSentence ? (
                <>
                  <p className="text-label-md text-on-surface-variant">Read this aloud:</p>
                  <p className="bg-surface-container p-sm rounded-lg text-on-surface text-center italic">&ldquo;{speech.expectedSentence}&rdquo;</p>
                </>
              ) : (
                <p className="text-label-md text-on-surface-variant">
                  {needs.face && !face.verified ? 'Starts after the face check.' : 'You will read one short sentence aloud.'}
                </p>
              )}
              {speech.recognizedSentence && (
                <p className="text-label-md text-on-surface-variant">We heard: &ldquo;{speech.recognizedSentence}&rdquo; ({speech.similarity}% match, 90% needed)</p>
              )}
              <Problem>{speech.status === 'failed' ? speech.error : null}</Problem>
              {speech.status === 'running' && <p className="text-label-md text-primary font-bold" role="status">Listening... speak now</p>}
              {speech.status === 'idle' && (!needs.face || face.verified) && (
                <button onClick={speech.startVerification} className="self-start h-10 px-md bg-primary text-on-primary rounded-lg font-bold">Start voice check</button>
              )}
              {speech.status === 'failed' && (
                speech.attempts < speech.maxAttempts
                  ? <button onClick={speech.retry} className="self-start h-10 px-md bg-primary text-on-primary rounded-lg font-bold">Try again ({speech.maxAttempts - speech.attempts} left)</button>
                  : <button onClick={speech.reset} className="self-start h-10 px-md border border-outline-variant rounded-lg font-bold">Start the voice check over</button>
              )}
            </CheckCard>
          )}

          {needs.hardware && (
            <CheckCard icon="laptop_mac" title="Device" state={stateOf(byKey.hardware)}>
              <ul className="space-y-xs">
                {needs.face && (
                  <Row ok={face.cameraReady} label="Webcam" detail={face.cameraReady ? 'Working' : face.error ? 'Blocked' : hardware.checks.camera.available ? 'Starting...' : 'Not found'} />
                )}
                {(needs.noise || needs.speech) && (
                  <Row ok={hardware.checks.microphone.available && hardware.checks.permissions.microphone !== 'denied'} label="Microphone"
                    detail={!hardware.checks.microphone.available ? 'Not found' : hardware.checks.permissions.microphone === 'denied' ? 'Blocked' : 'Found'} />
                )}
                <Row ok={hardware.checks.internet.online} label="Internet" detail={hardware.checks.internet.online ? 'Online' : 'Offline'} />
              </ul>
              <Problem>{byKey.hardware?.error}</Problem>
            </CheckCard>
          )}

          {needs.noise && (
            <CheckCard icon="volume_up" title="Background noise" state={stateOf(byKey.noise)}>
              {needs.face && !face.verified && noise.status !== 'passed' ? (
                <p className="text-label-md text-on-surface-variant">Starts after the face check.</p>
              ) : (
                <>
                  <div className="flex items-end gap-0.5 h-10" aria-hidden="true">
                    {noise.waveform.map((v, i) => (
                      <div key={i} className="flex-1 rounded-full bg-primary/60" style={{ height: `${Math.max(2, v * 40)}px` }} />
                    ))}
                  </div>
                  <p className="text-label-md">
                    Level: <span className={`font-bold ${noiseTone}`}>{noise.classification}</span> ({noise.noiseLevel}%)
                  </p>
                </>
              )}
              <Problem>{byKey.noise?.error}</Problem>
              {noise.status === 'failed' && (
                <button onClick={() => { noise.stopMonitoring(); noise.reset(); }} className="self-start h-10 px-md border border-outline-variant rounded-lg font-bold">
                  Check again
                </button>
              )}
            </CheckCard>
          )}

          {needs.screen && (
            <CheckCard icon="fullscreen" title="Fullscreen" state={stateOf(byKey.screen)}>
              <p className="text-label-md text-on-surface-variant">
                {screen.isFullscreen ? 'Fullscreen is on. Stay in it until the exam ends.' : 'The exam runs in fullscreen.'}
              </p>
              <Problem>{byKey.screen?.error || (!screen.isFullscreen ? screen.requestError : null)}</Problem>
              {!screen.isFullscreen && screen.tabSwitches < 3 && (
                <button onClick={() => screen.requestFullscreen()} className="self-start h-10 px-md bg-primary text-on-primary rounded-lg font-bold">Enter fullscreen</button>
              )}
              {screen.tabSwitches >= 3 && (
                <button onClick={screen.reset} className="self-start h-10 px-md border border-outline-variant rounded-lg font-bold">Start the fullscreen check over</button>
              )}
            </CheckCard>
          )}
        </div>

        <aside className="bg-surface-container-lowest p-md rounded-xl border border-outline-variant space-y-md lg:sticky lg:top-24">
          <h2 className="text-headline-sm font-bold text-on-surface">Checklist</h2>
          <ul className="space-y-xs">
            {checks.map(c => (
              <li key={c.key} className="flex items-center gap-sm">
                <Icon name={c.ok ? 'check_circle' : c.error ? 'error' : 'radio_button_unchecked'}
                  className={c.ok ? 'text-on-tertiary-container' : c.error ? 'text-error' : 'text-on-surface-variant'} fill={c.ok} />
                <span className={c.ok ? 'text-on-surface' : 'text-on-surface-variant'}>{c.label}</span>
              </li>
            ))}
          </ul>
          <div className="p-sm rounded-lg bg-surface-container-low">
            <p className="text-label-sm font-bold text-on-surface-variant">Next step</p>
            <p className="text-on-surface text-label-md mt-xs" role="status" aria-live="polite">{nextHint}</p>
          </div>
          {monitor.proceedError && <Problem>{monitor.proceedError}</Problem>}
          <button
            onClick={monitor.handleProceed}
            disabled={!monitor.allVerified || monitor.submitting}
            className="w-full h-12 bg-primary text-on-primary rounded-lg font-bold disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {monitor.submitting ? 'Saving your check...' : 'Enter exam'}
          </button>
          <p className="text-label-sm text-on-surface-variant">Refreshing this page restarts the checks.</p>
        </aside>
      </div>
    </div>
  );
}

function Row({ ok, label, detail }) {
  return (
    <li className="flex items-center justify-between">
      <span className="flex items-center gap-sm">
        <Icon name={ok ? 'check_circle' : 'radio_button_unchecked'} className={ok ? 'text-on-tertiary-container' : 'text-on-surface-variant'} fill={ok} />
        {label}
      </span>
      <span className="text-label-md text-on-surface-variant">{detail}</span>
    </li>
  );
}
