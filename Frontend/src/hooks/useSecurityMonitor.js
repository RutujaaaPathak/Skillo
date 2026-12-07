import { useState, useRef, useCallback, useEffect, useMemo } from 'react';
import { securityService } from '../services/securityService.js';
import { useFaceVerification } from './useFaceVerification.js';
import { useObjectDetection } from './useObjectDetection.js';
import { useSpeechVerification } from './useSpeechVerification.js';
import { useAmbientNoise } from './useAmbientNoise.js';
import { useHardwareVerification } from './useHardwareVerification.js';
import { useScreenIntegrity } from './useScreenIntegrity.js';

// `required` is the list of checks this exam needs (from the server, see
// GET /security/requirements). Checks the exam does not use are skipped and
// never open the camera or microphone. Until it arrives, nothing starts.
export function useSecurityMonitor({ onProceed, required }) {
  const needs = useMemo(() => {
    const set = new Set(required || []);
    return {
      loaded: Array.isArray(required),
      face: set.has('face_verification') || set.has('object_detection'),
      speech: set.has('speech_verification'),
      hardware: set.has('hardware_check'),
      noise: set.has('noise_check'),
      screen: set.has('screen_integrity'),
    };
  }, [required]);

  const face = useFaceVerification(needs.face);
  const objDetect = useObjectDetection(face.videoRef, needs.face);
  const speech = useSpeechVerification();
  const noise = useAmbientNoise();
  const hardware = useHardwareVerification({
    needCamera: needs.face,
    needMicrophone: needs.noise || needs.speech,
  });
  const screen = useScreenIntegrity();

  // Try fullscreen once the requirements are known. Browsers allow this only
  // right after a click, so the page also offers an "Enter fullscreen" button.
  const requestFullscreen = screen.requestFullscreen;
  useEffect(() => {
    if (needs.screen) requestFullscreen(true);
  }, [needs.screen, requestFullscreen]);

  const [proceedError, setProceedError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);

  const prohibitedObjects = objDetect.prohibitedObjects;
  const faceBlocked = prohibitedObjects.length > 0;

  // A phone or laptop in view restarts face verification.
  const faceBlockedPrevRef = useRef(false);
  const resetFace = face.reset;
  const resetObjects = objDetect.reset;
  useEffect(() => {
    if (faceBlocked !== faceBlockedPrevRef.current) {
      faceBlockedPrevRef.current = faceBlocked;
      if (faceBlocked) {
        resetFace();
        resetObjects();
      }
    }
  }, [faceBlocked, resetFace, resetObjects]);

  // One entry per check the exam needs: is it done, and what is wrong if not.
  const checks = useMemo(() => {
    const list = [];
    if (needs.face) {
      list.push({
        key: 'face', names: ['face_verification', 'object_detection'], label: 'Face check',
        ok: face.verified && !faceBlocked,
        error: faceBlocked ? 'Move phones and laptops out of view of the camera.' : face.error,
      });
    }
    if (needs.speech) {
      list.push({ key: 'speech', names: ['speech_verification'], label: 'Voice check', ok: speech.passed, error: speech.status === 'failed' ? speech.error : null });
    }
    if (needs.hardware) {
      list.push({ key: 'hardware', names: ['hardware_check'], label: 'Device check', ok: hardware.status === 'passed', error: hardware.status === 'failed' ? hardware.error : null });
    }
    if (needs.noise) {
      list.push({ key: 'noise', names: ['noise_check'], label: 'Background noise', ok: noise.status === 'passed', error: noise.status === 'failed' ? noise.error : null });
    }
    if (needs.screen) {
      list.push({ key: 'screen', names: ['screen_integrity'], label: 'Fullscreen', ok: screen.status === 'passed', error: screen.status === 'failed' ? screen.error : null });
    }
    return list;
  }, [needs, face.verified, face.error, faceBlocked, speech.passed, speech.status, speech.error,
    hardware.status, hardware.error, noise.status, noise.error, screen.status, screen.error]);

  const doneCount = checks.filter(c => c.ok).length;
  const allVerified = needs.loaded && checks.every(c => c.ok);
  const overallScore = checks.length ? Math.round((doneCount / checks.length) * 100) : 0;

  // Keep listening for background noise until everything has passed, then
  // free the microphone before the exam starts; listen again if a check fails.
  const noiseRunningRef = useRef(false);
  const startNoise = noise.startMonitoring;
  const stopNoise = noise.stopMonitoring;
  const noiseCanStart = needs.noise && (!needs.face || face.verified);
  useEffect(() => {
    if (!noiseCanStart) return;
    if (allVerified && noiseRunningRef.current) {
      noiseRunningRef.current = false;
      stopNoise();
    } else if (!allVerified && !noiseRunningRef.current) {
      noiseRunningRef.current = true;
      startNoise();
    }
  }, [noiseCanStart, allVerified, startNoise, stopNoise]);

  const handleProceed = useCallback(async () => {
    if (submittingRef.current) return;
    const failing = checks.find(c => !c.ok);
    if (failing) {
      setProceedError(failing.error || `${failing.label} is not finished yet.`);
      return;
    }
    submittingRef.current = true;
    setSubmitting(true);
    setProceedError(null);

    const results = [];
    const allNames = ['face_verification', 'object_detection', 'speech_verification', 'hardware_check', 'noise_check', 'screen_integrity'];
    for (const name of allNames) {
      const check = checks.find(c => c.names.includes(name));
      results.push({ check_name: name, status: check ? (check.ok ? 'passed' : 'failed') : 'skipped', details: {} });
    }

    try {
      const res = await securityService.submitReport({
        exam_id: Number(localStorage.getItem('active_exam_id')) || null,
        overall_score: overallScore,
        risk_level: overallScore >= 75 ? 'Low' : overallScore >= 50 ? 'Medium' : 'High',
        results,
        client_timestamp: new Date().toISOString(),
      });
      // The server must record a pass, or the exam will refuse to start.
      if (!res?.passed) {
        setProceedError(res?.message || 'Security check could not be confirmed. Please try again.');
        return;
      }
    } catch (err) {
      console.error('Report submission failed:', err);
      setProceedError(err?.message || 'Could not save your security check. Check your connection and try again.');
      return;
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
    if (onProceed) onProceed();
  }, [checks, overallScore, onProceed]);

  return {
    needs, checks, doneCount,
    face, prohibitedObjects, objModelLoaded: objDetect.modelLoaded, objModelError: objDetect.modelError,
    speech, noise, hardware, screen,
    allVerified, overallScore, proceedError, submitting, handleProceed,
  };
}
