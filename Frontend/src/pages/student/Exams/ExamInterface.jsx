import { useMemo, useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../../../hooks/useAuth.js';
import { useBlazeFaceTracking, convertBlazeFaceToTrackingFormat } from '../../../hooks/useBlazeFaceTracking.js';
import Icon from '../../../components/Icon.jsx';
import { api } from '../../../services/api.js';
import { proctorBufferService } from '../../../services/proctorBufferService.js';
import { GAZE_THRESHOLDS, computeGazeMetrics, smoothGazeHistory, computeBaseline, classifyGazeState } from '../../../utils/gazeEstimation.js';
import { useObjectDetection } from '../../../hooks/useObjectDetection.js';
import useLiveShare from '../../../hooks/useLiveShare.js';
import AskTeacher from './AskTeacher.jsx';
import { useTextSize } from '../../../hooks/useTextSize.js';

export default function ExamInterface() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [current, setCurrent] = useState(1);
  const [selectedAnswers, setSelectedAnswers] = useState({});
  const [questionsData, setQuestionsData] = useState([]);
  const [exam, setExam] = useState(null);
  const [timeRemaining, setTimeRemaining] = useState(null);
  const [errorState, setErrorState] = useState(null);
  const [sessionToken, setSessionToken] = useState(localStorage.getItem('session_token'));
  // Event types the server records for this exam (from the package), and
  // whether webcam frames go to the vision AI. Older packages lack both.
  const [serverEventTypes, setServerEventTypes] = useState(null);
  const [visionEnabled, setVisionEnabled] = useState(false);
  // Questions the student marked to come back to: { [questionId]: true }.
  const [flagged, setFlagged] = useState({});
  // pending: changed, not sent yet · saving · synced: server has it ·
  // local: only on this device (offline or the server did not answer).
  const [saveState, setSaveState] = useState('idle');
  const [lastSyncedAt, setLastSyncedAt] = useState(null);
  const [isOnline, setIsOnline] = useState(() => navigator.onLine);
  const [confirmingSubmit, setConfirmingSubmit] = useState(false);
  // From the teacher's live room: messages, extra time, ending the exam.
  const [teacherNotes, setTeacherNotes] = useState([]);
  const [teacherMessages, setTeacherMessages] = useState([]);
  // Questions this student sent the teacher, and the box to write one.
  const [asked, setAsked] = useState([]);
  const [asking, setAsking] = useState(false);
  const [askText, setAskText] = useState('');
  const sessionTokenRef = useRef(sessionToken);
  useEffect(() => { sessionTokenRef.current = sessionToken; }, [sessionToken]);

  // Latest values for callbacks that outlive a render (timer, proctor hooks,
  // auto-submit). Reading state from those closures returned stale data.
  const selectedAnswersRef = useRef({});
  const questionsDataRef = useRef([]);
  const deadlineRef = useRef(null);
  const submittingRef = useRef(false);
  const syncAnswersRef = useRef(null);
  const warningTimerRef = useRef(null);
  useEffect(() => { selectedAnswersRef.current = selectedAnswers; }, [selectedAnswers]);
  useEffect(() => { questionsDataRef.current = questionsData; }, [questionsData]);

  // Load offline exam package on mount. The server resumes the student's
  // open session, so a reload keeps the same paper, answers and deadline.
  useEffect(() => {
    const applyPackage = (pkg) => {
      // The server already orders (and, when enabled, shuffles) the questions.
      if (pkg?.questions) setQuestionsData(pkg.questions);
      if (pkg?.exam) setExam(pkg.exam);
      if (Array.isArray(pkg?.enabled_event_types)) setServerEventTypes(pkg.enabled_event_types);
      setVisionEnabled(!!pkg?.vision_proctoring_enabled);
      if (!pkg?.session_token) return;

      const token = pkg.session_token;
      const deadlineKey = `exam_deadline_${token}`;
      if (typeof pkg.time_remaining_seconds === 'number' && pkg.fetched_at_ms) {
        const deadline = pkg.fetched_at_ms + pkg.time_remaining_seconds * 1000;
        localStorage.setItem(deadlineKey, String(deadline));
      }
      let deadline = parseInt(localStorage.getItem(deadlineKey) || '', 10);
      if (!deadline && pkg.exam) {
        deadline = Date.now() + pkg.exam.duration_minutes * 60 * 1000;
        localStorage.setItem(deadlineKey, String(deadline));
      }
      deadlineRef.current = deadline;
      setTimeRemaining(Math.max(0, Math.ceil((deadline - Date.now()) / 1000)));

      try {
        const savedAnswers = JSON.parse(localStorage.getItem(`exam_answers_${token}`) || '{}');
        if (savedAnswers && typeof savedAnswers === 'object') setSelectedAnswers(savedAnswers);
      } catch { /* ignore corrupt local copy */ }
      try {
        const savedFlags = JSON.parse(localStorage.getItem(`exam_flags_${token}`) || '{}');
        if (savedFlags && typeof savedFlags === 'object') setFlagged(savedFlags);
      } catch { /* ignore corrupt local copy */ }

      const savedWarnings = parseInt(localStorage.getItem(`exam_warning_count_${token}`) || '0', 10);
      warningCountRef.current = savedWarnings;
      setWarningCount(savedWarnings);
      tabSwitchCountRef.current = parseInt(localStorage.getItem(`exam_tab_switches_${token}`) || '0', 10) || 0;
      setTabSwitches(tabSwitchCountRef.current);

      localStorage.setItem('session_token', token);
      setSessionToken(token);
    };

    const activeExamId = localStorage.getItem('active_exam_id');
    const cachedStr = localStorage.getItem('offline_package');
    let cached = null;
    if (cachedStr) {
      try { cached = JSON.parse(cachedStr); } catch (e) { console.error("Failed to parse offline package:", e); }
    }
    if (cached && String(cached.exam?.id) === String(activeExamId)) {
      applyPackage(cached);
    }

    if (activeExamId) {
      api.get(`/students/exams/${activeExamId}/offline-package`)
        .then(pkg => {
          if (!pkg) return;
          const withTime = { ...pkg, fetched_at_ms: Date.now() };
          localStorage.setItem('offline_package', JSON.stringify(withTime));
          applyPackage(withTime);
        })
        .catch(e => {
          console.error("Failed to fetch offline package:", e);
          // Keep going on the cached copy when the network is down.
          if (!cached) {
            setErrorState(e?.message || "Could not load exam questions. Please check your connection and try again.");
          }
        });
    }
  }, []);

  // Countdown, anchored to a deadline so refreshing the page cannot add time.
  useEffect(() => {
    if (questionsData.length === 0 || !deadlineRef.current) return;
    const timer = setInterval(() => {
      const left = Math.max(0, Math.ceil((deadlineRef.current - Date.now()) / 1000));
      setTimeRemaining(left);
      if (left <= 0) {
        clearInterval(timer);
        autoSubmitRef.current?.();
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [questionsData, sessionToken]);

  const time = useMemo(() => {
    if (timeRemaining == null) return '--:--:--';
    const hrs = Math.floor(timeRemaining / 3600);
    const mins = Math.floor((timeRemaining % 3600) / 60);
    const secs = timeRemaining % 60;
    return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  }, [timeRemaining]);

  // Proctoring States
  const [isFullscreen, setIsFullscreen] = useState(() => Boolean(document.fullscreenElement || document.webkitFullscreenElement));
  const [warningCount, setWarningCount] = useState(0);
  const textSize = useTextSize();
  const [logs, setLogs] = useState([]);
  const [riskScore, setRiskScore] = useState(0.0);
  const riskScoreRef = useRef(0);
  useEffect(() => { riskScoreRef.current = riskScore; }, [riskScore]);
  const [cameraStatus, setCameraStatus] = useState('inactive');
  
  // Real-time proctor statuses
  const [proctorStatus, setProctorStatus] = useState({
    faceVisible: true,
    faceCount: 1,
    gazeOk: true,
    tabLocked: true,
    fullscreenOk: true,
    cameraOk: true,
  });

  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const analysisIntervalRef = useRef(null);
  const cameraBlockedLoggedRef = useRef(false);
  
  // ── Proctoring Time Thresholds (milliseconds) ──
  const PROCTORING_THRESHOLDS = {
    NO_FACE_WARNING: 3000,
    NO_FACE_VIOLATION: 10000,
    MULTIPLE_FACE_WARNING: 3000,
    MULTIPLE_FACE_VIOLATION: 7000,
  };

  // ── Smoothing & cooldown config ──
  const PROCTOR_CFG = {
    SMOOTHING_ALPHA: 0.06,
    WARNING_COOLDOWN_MS: 10000,
  };

  // ── Face state machine refs (time-based continuous duration) ──
  const noFaceStartRef = useRef(0);                // timestamp when no-face began (0 = face present)
  const noFaceStateRef = useRef('NORMAL');          // NORMAL | NO_FACE_PENDING | NO_FACE_WARNING | NO_FACE_VIOLATION
  const noFaceViolationLoggedRef = useRef(false);   // prevent duplicate logging per incident

  const multiFaceStartRef = useRef(0);              // timestamp when multi-face began (0 = single face)
  const multiFaceStateRef = useRef('NORMAL');        // NORMAL | MULTI_FACE_PENDING | MULTI_FACE_WARNING | MULTI_FACE_VIOLATION
  const multiFaceViolationLoggedRef = useRef(false); // prevent duplicate logging per incident

  const lookingAwayTimerRef = useRef(0);
  const warningCountRef = useRef(0);
  const tabSwitchCountRef = useRef(0);  // against the exam's tab switch limit
  const [tabSwitches, setTabSwitches] = useState(0);
  const lastEventTimeRef = useRef({});  // cooldown per event type

  const smoothedPosRef = useRef({ x: 0.5, y: 0.5 });
  const gazeAwayRef = useRef(false);
  const lastWarnRef = useRef(0);
  const gazeConfidenceRef = useRef(1.0);
  const faceLastSeenRef = useRef(Date.now());

  // ── Gaze state machine refs (time-based, same pattern as face detection) ──
  const gazeStateRef = useRef('GAZE_CENTER');
  const gazeDeviationStartRef = useRef(0);
  const gazeViolationLoggedRef = useRef(false);
  const gazeHistoryRef = useRef([]);
  const gazeBaselineRef = useRef(null);
  const gazeCalibratingRef = useRef(true);
  const gazeCalibrationSamplesRef = useRef([]);
  const lastPhoneViolationRef = useRef(0);
  const highRiskTriggeredRef = useRef(false);
  const [activeWarning, setActiveWarning] = useState(null); // { reason, count, max }
  const [faceAlert, setFaceAlert] = useState(null); // { type: 'no_face'|'multiple_faces', level: 'warning'|'violation', duration: number }
  const [gazeAlert, setGazeAlert] = useState(null); // { direction, duration } | null

  // ── Proctor config derived from exam ──
  const proctorConfig = useMemo(() => {
    if (!exam) {
      return { camera: false, face: false, multiPerson: false, phone: false, screen: false, fullscreen: false, microphone: false, tabLimit: 0 };
    }
    // With the camera off for this exam, nothing camera-based runs at all.
    const camera = exam.camera_required ?? true;
    return {
      camera,
      face: camera && (exam.face_detection_enabled ?? true),
      multiPerson: camera && (exam.multiple_person_detection_enabled ?? true),
      phone: camera && (exam.phone_detection_enabled ?? true),
      screen: exam.screen_monitoring_enabled ?? true,
      fullscreen: exam.fullscreen_required ?? true,
      microphone: exam.microphone_required ?? true,
      // 0 means no limit.
      tabLimit: Math.max(0, exam.tab_switch_limit ?? 0),
    };
  }, [exam]);

  const isEventEnabled = useCallback((eventType) => {
    // The server decides from the exam's monitoring level. Mirroring that
    // list means the student is never warned for an event the server ignores.
    // 'high_risk' is the client's own rule on top of the server's score.
    if (serverEventTypes) return eventType === 'high_risk' || serverEventTypes.includes(eventType);
    const faceEvents = ['no_face_detected', 'no_face', 'looking_away', 'face_mismatch', 'student_verified', 'camera_blocked'];
    const multiPersonEvents = ['multiple_faces_detected', 'multiple_faces'];
    const phoneEvents = ['phone_detected'];
    const screenEvents = ['tab_switch', 'window_blur', 'fullscreen_exit', 'devtools_opened', 'copy_paste', 'right_click'];
    if (faceEvents.includes(eventType)) return proctorConfig.face;
    if (multiPersonEvents.includes(eventType)) return proctorConfig.multiPerson;
    if (phoneEvents.includes(eventType)) return proctorConfig.phone;
    if (screenEvents.includes(eventType)) return proctorConfig.screen;
    return true;
  }, [proctorConfig, serverEventTypes]);

  const isCurrentlyFullscreen = () => {
    return !!(
      document.fullscreenElement ||
      document.webkitFullscreenElement ||
      document.mozFullScreenElement ||
      document.msFullscreenElement
    );
  };

  const hasBeenFullscreenRef = useRef(isCurrentlyFullscreen());

  // Listen for fullscreen changes; log violation on exit
  useEffect(() => {
    const checkFullscreen = () => {
      const isFull = isCurrentlyFullscreen();
      setIsFullscreen(isFull);
      setProctorStatus(prev => ({ ...prev, fullscreenOk: isFull }));
      if (isFull) {
        hasBeenFullscreenRef.current = true;
      } else if (hasBeenFullscreenRef.current) {
        handleSecurityViolation("fullscreen_exit", "Fullscreen mode was exited.");
      }
    };

    document.addEventListener('fullscreenchange', checkFullscreen);
    document.addEventListener('webkitfullscreenchange', checkFullscreen);
    document.addEventListener('mozfullscreenchange', checkFullscreen);
    document.addEventListener('MSFullscreenChange', checkFullscreen);
    
    // Mark initial state
    if (isCurrentlyFullscreen()) {
      hasBeenFullscreenRef.current = true;
    }
    return () => {
      document.removeEventListener('fullscreenchange', checkFullscreen);
      document.removeEventListener('webkitfullscreenchange', checkFullscreen);
      document.removeEventListener('mozfullscreenchange', checkFullscreen);
      document.removeEventListener('MSFullscreenChange', checkFullscreen);
    };
  }, [sessionToken, proctorConfig]);

  // Request fullscreen via user gesture — called from the shield button
  const requestFullscreen = () => {
    const elem = document.documentElement || document.body;
    const alertFailed = () => {
      console.warn("Fullscreen request was rejected. If you are viewing this page inside an IDE/Editor preview frame, please open the website in a standard browser tab (e.g., http://localhost:5173) to allow secure fullscreen lockdown.");
    };

    if (elem.requestFullscreen) {
      elem.requestFullscreen().then(() => {
        setIsFullscreen(true);
      }).catch(err => {
        console.error("Fullscreen request rejected:", err);
        alertFailed();
      });
    } else if (elem.webkitRequestFullscreen) {
      try {
        elem.webkitRequestFullscreen();
        setIsFullscreen(true);
      } catch (e) {
        console.error("WebKit fullscreen error:", e);
        alertFailed();
      }
    } else if (elem.msRequestFullscreen) {
      try {
        elem.msRequestFullscreen();
        setIsFullscreen(true);
      } catch (e) {
        console.error("MS fullscreen error:", e);
        alertFailed();
      }
    } else if (elem.mozRequestFullScreen) {
      try {
        elem.mozRequestFullScreen();
        setIsFullscreen(true);
      } catch (e) {
        console.error("Mozilla fullscreen error:", e);
        alertFailed();
      }
    } else {
      alertFailed();
    }
  };




// Initialize BlazeFace face tracking (at top level, NOT inside useEffect)
  const { stopTracking: stopBlazeFaceTracking } = useBlazeFaceTracking({
    videoRef,
    enabled: proctorConfig.face,
    onFaces: (faces, videoWidth, videoHeight) => {
      const data = convertBlazeFaceToTrackingFormat(faces, videoWidth, videoHeight);
      const now = Date.now();

      if (data.length === 0) {
        gazeConfidenceRef.current = Math.max(0.0, gazeConfidenceRef.current - 0.02);
        multiFaceStartRef.current = 0;
        multiFaceStateRef.current = 'NORMAL';
        multiFaceViolationLoggedRef.current = false;

        if (noFaceStateRef.current === 'NORMAL') {
          noFaceStartRef.current = now;
          noFaceStateRef.current = 'NO_FACE_PENDING';
          noFaceViolationLoggedRef.current = false;
        }

        const duration = now - noFaceStartRef.current;

        if (duration >= PROCTORING_THRESHOLDS.NO_FACE_VIOLATION) {
          noFaceStateRef.current = 'NO_FACE_VIOLATION';
          setProctorStatus(prev => ({ ...prev, faceVisible: false, faceCount: 0 }));
          if (!noFaceViolationLoggedRef.current) {
            noFaceViolationLoggedRef.current = true;
            const conf = Math.round(gazeConfidenceRef.current * 10) / 10;
            const durSec = parseFloat((duration / 1000).toFixed(1));
            triggerViolation("Face not detected for extended period.", "no_face_detected", 0.5 + conf * 0.4, `Face not detected for ${durSec} seconds`);
            setFaceAlert({ type: 'no_face', level: 'violation', duration: durSec });
          }
        } else if (duration >= PROCTORING_THRESHOLDS.NO_FACE_WARNING) {
          noFaceStateRef.current = 'NO_FACE_WARNING';
          setProctorStatus(prev => ({ ...prev, faceVisible: false, faceCount: 0 }));
          const durSec = parseFloat((duration / 1000).toFixed(1));
          setFaceAlert({ type: 'no_face', level: 'warning', duration: durSec });
        } else {
          setProctorStatus(prev => ({ ...prev, faceVisible: true, faceCount: 0 }));
          setFaceAlert(null);
        }

        lookingAwayTimerRef.current = 0;

      } else if (data.length > 1) {
        noFaceStartRef.current = 0;
        noFaceStateRef.current = 'NORMAL';
        noFaceViolationLoggedRef.current = false;

        if (multiFaceStateRef.current === 'NORMAL') {
          multiFaceStartRef.current = now;
          multiFaceStateRef.current = 'MULTI_FACE_PENDING';
          multiFaceViolationLoggedRef.current = false;
        }

        const duration = now - multiFaceStartRef.current;

        if (duration >= PROCTORING_THRESHOLDS.MULTIPLE_FACE_VIOLATION) {
          multiFaceStateRef.current = 'MULTI_FACE_VIOLATION';
          setProctorStatus(prev => ({ ...prev, faceCount: data.length }));
          if (!multiFaceViolationLoggedRef.current) {
            multiFaceViolationLoggedRef.current = true;
            const durSec = parseFloat((duration / 1000).toFixed(1));
            triggerViolation("Multiple faces detected inside camera frame.", "multiple_faces_detected", 0.9, `Multiple faces detected for ${durSec} seconds`);
            setFaceAlert({ type: 'multiple_faces', level: 'violation', duration: durSec });
          }
        } else if (duration >= PROCTORING_THRESHOLDS.MULTIPLE_FACE_WARNING) {
          multiFaceStateRef.current = 'MULTI_FACE_WARNING';
          const durSec = parseFloat((duration / 1000).toFixed(1));
          setFaceAlert({ type: 'multiple_faces', level: 'warning', duration: durSec });
        }

        lookingAwayTimerRef.current = 0;

      } else {
        noFaceStartRef.current = 0;
        noFaceStateRef.current = 'NORMAL';
        noFaceViolationLoggedRef.current = false;
        multiFaceStartRef.current = 0;
        multiFaceStateRef.current = 'NORMAL';
        multiFaceViolationLoggedRef.current = false;
        setFaceAlert(null);

        faceLastSeenRef.current = now;
        gazeConfidenceRef.current = Math.min(1.0, gazeConfidenceRef.current + 0.05);
        setProctorStatus(prev => ({ ...prev, faceVisible: true, faceCount: 1 }));

        const rect = data[0];
        const vw = videoWidth || 320;
        const vh = videoHeight || 240;

        const faceCx = (rect.x + rect.width / 2) / vw;
        const faceCy = (rect.y + rect.height / 2) / vh;

        const a = PROCTOR_CFG.SMOOTHING_ALPHA;
        const p = smoothedPosRef.current;
        const sx = p.x + a * (faceCx - p.x);
        const sy = p.y + a * (faceCy - p.y);
        smoothedPosRef.current = { x: sx, y: sy };

        // ── Gaze estimation using BlazeFace landmarks ──
        const landmarks = rect.landmarks;
        const metrics = computeGazeMetrics(
          landmarks,
          { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
          vw, vh
        );

        // Auto-calibration: collect baseline samples at the start
        if (gazeCalibratingRef.current) {
          gazeCalibrationSamplesRef.current.push(metrics);
          if (gazeCalibrationSamplesRef.current.length >= GAZE_THRESHOLDS.CALIBRATION_FRAMES) {
            gazeBaselineRef.current = computeBaseline(gazeCalibrationSamplesRef.current);
            gazeCalibratingRef.current = false;
          }
        }

        // Rolling history for temporal smoothing
        gazeHistoryRef.current.push(metrics);
        if (gazeHistoryRef.current.length > GAZE_THRESHOLDS.SMOOTHING_WINDOW) {
          gazeHistoryRef.current.shift();
        }

        const smoothed = smoothGazeHistory(gazeHistoryRef.current);
        const gazeResult = classifyGazeState(smoothed, gazeBaselineRef.current);

        // ── Gaze state machine (time-based, same pattern as face detection) ──
        if (gazeResult.state === 'GAZE_CENTER') {
          gazeDeviationStartRef.current = 0;
          gazeStateRef.current = 'GAZE_CENTER';
          gazeViolationLoggedRef.current = false;
          setGazeAlert(null);
          if (gazeAwayRef.current) {
            gazeAwayRef.current = false;
            setProctorStatus(prev => ({ ...prev, gazeOk: true }));
          }
        } else if (gazeResult.state === 'GAZE_SLIGHT_DEVIATION' || gazeResult.state === 'GAZE_UNKNOWN') {
          gazeDeviationStartRef.current = 0;
          gazeStateRef.current = gazeResult.state;
          setGazeAlert(null);
        } else {
          if (gazeDeviationStartRef.current === 0) {
            gazeDeviationStartRef.current = now;
            gazeStateRef.current = 'GAZE_PENDING';
            gazeViolationLoggedRef.current = false;
          }

          const duration = now - gazeDeviationStartRef.current;
          const durSec = parseFloat((duration / 1000).toFixed(1));

          if (duration >= GAZE_THRESHOLDS.VIOLATION_DURATION) {
            gazeStateRef.current = 'GAZE_VIOLATION';
            gazeAwayRef.current = true;
            setProctorStatus(prev => ({ ...prev, gazeOk: false }));
            setGazeAlert({ direction: gazeResult.direction, duration: durSec, level: 'violation' });
            if (!gazeViolationLoggedRef.current) {
              gazeViolationLoggedRef.current = true;
              logProctorViolation("looking_away", 0.65, { duration_seconds: durSec, direction: gazeResult.direction }, `Gaze ${gazeResult.direction} for ${durSec}s`);
              addLogEntry(`[Proctoring] Gaze deviation (${gazeResult.direction}) for ${durSec}s`, 'warning');
            }
          } else if (duration >= GAZE_THRESHOLDS.WARNING_DURATION) {
            gazeStateRef.current = 'GAZE_WARNING';
            gazeAwayRef.current = true;
            setProctorStatus(prev => ({ ...prev, gazeOk: false }));
            setGazeAlert({ direction: gazeResult.direction, duration: durSec, level: 'warning' });
          }
        }
      }
    },
  });

  // Stop camera, face tracking and frame analysis. Lives at component scope
  // because the violation handler and both submit paths call it.
  const cleanupWebcam = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(t => t.stop());
      streamRef.current = null;
    }
    if (stopBlazeFaceTracking) {
      stopBlazeFaceTracking();
    }
    if (analysisIntervalRef.current) {
      clearInterval(analysisIntervalRef.current);
      analysisIntervalRef.current = null;
    }
  };

  // Initialize COCO-SSD object detection for phone detection
  const { prohibitedObjects } = useObjectDetection(videoRef, proctorConfig.phone);

  // Phone detection: trigger violation when a cell phone is visible in the camera
  useEffect(() => {
    if (!proctorConfig.phone) return;
    if (prohibitedObjects.includes('cell phone')) {
      const now = Date.now();
      if (now - lastPhoneViolationRef.current >= 10000) {
        lastPhoneViolationRef.current = now;
        triggerViolation("Mobile phone detected inside proctor frame!", "phone_detected", 0.95);
      }
    }
  }, [prohibitedObjects, proctorConfig.phone]);

  // Request camera and setup tracking
  useEffect(() => {
    if (!exam) return;
    let cancelled = false;
    const micRequired = proctorConfig.microphone;
    if (!proctorConfig.camera) {
      setCameraStatus('not_used');
      if (!micRequired) return;
    }
    navigator.mediaDevices.getUserMedia({ video: proctorConfig.camera, audio: micRequired })
      .then(stream => {
        // The effect re-runs when the fresh package replaces the cached one;
        // a stream that arrives after cleanup must be stopped, not leaked.
        if (cancelled) {
          stream.getTracks().forEach(t => t.stop());
          return;
        }
        streamRef.current = stream;
        // Microphone-only exams keep the stream but have no video to show.
        if (proctorConfig.camera) setCameraStatus('active');
        if (proctorConfig.camera && videoRef.current) {
          videoRef.current.srcObject = stream;
        }
        // Tell the student if the microphone stops (unplugged, revoked).
        // This is a notice, not a strike: a quiet room is not cheating.
        stream.getAudioTracks().forEach(track => {
          track.addEventListener('ended', () => {
            addLogEntry('Microphone stopped. Please reconnect it.', 'warning');
          });
        });
      })
      .catch(err => {
        if (cancelled) return;
        console.error("Camera access blocked inside interface:", err);
        if (!proctorConfig.camera) {
          addLogEntry('Microphone blocked. Allow microphone access in your browser.', 'warning');
          return;
        }
        setCameraStatus('permission_denied');
        setProctorStatus(prev => ({ ...prev, cameraOk: false }));
        // Once per page load: the effect re-runs when the fresh package
        // arrives, and a second copy doubled the student's risk.
        if (isEventEnabled('camera_blocked') && !cameraBlockedLoggedRef.current) {
          cameraBlockedLoggedRef.current = true;
          logProctorViolation("camera_blocked", 1.0, { error: err.name || err.message });
        }
      });

    // Frames go to the server's vision AI only when the deployment has it
    // switched on. On-device models above do the routine checks.
    const anyAiEnabled = proctorConfig.face || proctorConfig.multiPerson || proctorConfig.phone;
    if (visionEnabled && anyAiEnabled) {
      analysisIntervalRef.current = setInterval(() => {
        captureAndAnalyzeFrame();
      }, 20000);
    }

    return () => {
      cancelled = true;
      // Only the stream and frame timer: face tracking keeps running across
      // re-runs (it would not restart) and stops itself on unmount.
      if (streamRef.current) {
        streamRef.current.getTracks().forEach(t => t.stop());
        streamRef.current = null;
      }
      if (analysisIntervalRef.current) {
        clearInterval(analysisIntervalRef.current);
        analysisIntervalRef.current = null;
      }
    };
  }, [proctorConfig, exam, visionEnabled]);

  // Periodically flush buffered proctor events
  useEffect(() => {
    const interval = setInterval(async () => {
      try {
        const synced = await proctorBufferService.flush();
        if (synced > 0) addLogEntry(`Synced ${synced} buffered events`, 'success');
      } catch {}
    }, 5000);
    return () => clearInterval(interval);
  }, []);

  // No "silent microphone" rule: a quiet room gave honest students a strike
  // every minute. A microphone that stops is reported in the camera effect.

  // Visibility (Tab switch) & Window Blur listener
  useEffect(() => {
    const handleVisibilityChange = () => {
      if (document.visibilityState === 'hidden') {
        handleSecurityViolation("tab_switch", "Tab switching is not allowed.");
      }
    };
    
    const handleBlur = () => {
      setProctorStatus(prev => ({ ...prev, tabLocked: false }));
      handleSecurityViolation("tab_switch", "Tab switching is not allowed.");
    };

    const handleFocus = () => {
      setProctorStatus(prev => ({ ...prev, tabLocked: true }));
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);
    window.addEventListener('blur', handleBlur);
    window.addEventListener('focus', handleFocus);

    return () => {
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      window.removeEventListener('blur', handleBlur);
      window.removeEventListener('focus', handleFocus);
    };
  }, [sessionToken, proctorConfig]);


  // Disable Right-Click and Common Dev Shortcut Keys
  useEffect(() => {
    const handleContextMenu = (e) => {
      e.preventDefault();
      // Blocked and logged, but a warning only: it is usually accidental.
      handleSecurityViolation("right_click", "Right-click is disabled during the exam.");
    };

    const handleKeyDown = (e) => {
      // Escape
      if (e.key === 'Escape') {
        e.preventDefault();
        handleSecurityViolation("fullscreen_exit", "Escape key is not allowed during the exam.");
        return;
      }
      // F12
      if (e.key === 'F12') {
        e.preventDefault();
        triggerViolation("Developer tools blocked!", "devtools_opened", 0.95, "F12 key pressed");
      }
      // Ctrl+Shift+I / J / C
      if (e.ctrlKey && e.shiftKey && (e.key === 'I' || e.key === 'J' || e.key === 'C' || e.key === 'i' || e.key === 'j' || e.key === 'c')) {
        e.preventDefault();
        triggerViolation("Developer tools inspect blocked!", "devtools_opened", 0.95, "DevTools inspect keyboard shortcut");
      }
      // Ctrl+U (view source)
      if (e.ctrlKey && (e.key === 'u' || e.key === 'U')) {
        e.preventDefault();
        addLogEntry("Blocked View Source shortcut");
      }
      // Clipboard copy/paste block
      if (e.ctrlKey && (e.key === 'c' || e.key === 'x' || e.key === 'v' || e.key === 'C' || e.key === 'X' || e.key === 'V')) {
        e.preventDefault();
        handleSecurityViolation("copy_paste", "Copy, cut and paste are disabled during the exam.");
      }
    };

    const handleClipboard = (e) => {
      e.preventDefault();
      handleSecurityViolation("copy_paste", "Copy, cut and paste are disabled during the exam.");
    };

    document.addEventListener('contextmenu', handleContextMenu);
    document.addEventListener('keydown', handleKeyDown);
    document.addEventListener('copy', handleClipboard);
    document.addEventListener('cut', handleClipboard);
    document.addEventListener('paste', handleClipboard);

    return () => {
      document.removeEventListener('contextmenu', handleContextMenu);
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('copy', handleClipboard);
      document.removeEventListener('cut', handleClipboard);
      document.removeEventListener('paste', handleClipboard);
    };
  }, [warningCount, proctorConfig]);

  // When risk score exceeds 80, add a violation strike (once per crossing)
  useEffect(() => {
    if (riskScore >= 80.0) {
      if (!highRiskTriggeredRef.current) {
        highRiskTriggeredRef.current = true;
        triggerViolation("Risk score exceeded 80%.", "high_risk", 1.0, "Auto-triggered violation due to high risk score");
      }
    } else if (riskScore < 50.0) {
      highRiskTriggeredRef.current = false;
    }
  }, [riskScore]);

  // ── Cooldown check – prevents duplicate events within 2.5 s ──
  const isOnCooldown = (eventType) => {
    const now = Date.now();
    const last = lastEventTimeRef.current[eventType] || 0;
    if (now - last < 2500) return true;
    lastEventTimeRef.current[eventType] = now;
    return false;
  };

  const addLogEntry = (msg, type = 'info') => {
    const stamp = new Date().toLocaleTimeString();
    setLogs(prev => [{ time: stamp, text: msg, type }, ...prev]);
  };

  // Shows one warning at a time; a new one replaces the old and its timer.
  const showWarning = (warning, ms) => {
    clearTimeout(warningTimerRef.current);
    setActiveWarning(warning);
    if (ms) warningTimerRef.current = setTimeout(() => setActiveWarning(null), ms);
  };

  // General Violation triggers (increases warning counter, logs to DB)
  const triggerViolation = (userMessage, eventType, confidence, description = null) => {
    if (!isEventEnabled(eventType)) return;
    warningCountRef.current += 1;
    const newCount = warningCountRef.current;
    setWarningCount(newCount);
    addLogEntry(`[Violation] ${userMessage} (${newCount}/5)`, 'error');

    const token = localStorage.getItem('session_token');
    if (token) localStorage.setItem(`exam_warning_count_${token}`, String(newCount));

    logProctorViolation(eventType, confidence, { warning_number: newCount }, description || userMessage);

    const warning = { reason: userMessage, hint: VIOLATION_HINTS[eventType], count: newCount, max: 5, type: 'violation' };
    if (newCount >= 5) {
      showWarning(warning, 0);
      warningTimerRef.current = setTimeout(() => {
        setActiveWarning(null);
        // Submit properly (final answer sync), not just navigate away.
        autoSubmitRef.current?.();
      }, 2500);
    } else {
      // Long enough to read; the student can also close it.
      showWarning(warning, 8000);
    }
  };

  // ── Security violation handler: warning-based (tab, esc, fullscreen) ──
  const handleSecurityViolation = (eventType, reason) => {
    if (isOnCooldown(eventType)) return;
    if (!isEventEnabled(eventType)) return;

    // The teacher's tab switch limit: each switch counts, and reaching the
    // limit submits the exam. blur and visibilitychange both fire for one
    // switch; the cooldown above counts it once.
    const tabLimit = proctorConfig.tabLimit;
    if (eventType === 'tab_switch' && tabLimit > 0) {
      tabSwitchCountRef.current += 1;
      const n = tabSwitchCountRef.current;
      setTabSwitches(n);
      const token = sessionTokenRef.current || localStorage.getItem('session_token');
      if (token) localStorage.setItem(`exam_tab_switches_${token}`, String(n));
      addLogEntry(`[Security] Left the exam window (${n}/${tabLimit})`, 'error');
      logProctorViolation(eventType, 0.6, { tab_switch_number: n, tab_switch_limit: tabLimit }, reason);
      const warning = { reason: `You left the exam window (${n} of ${tabLimit} allowed).`, hint: VIOLATION_HINTS[eventType], count: n, max: tabLimit, type: 'violation', kind: 'tab' };
      if (n >= tabLimit) {
        showWarning({ ...warning, reason: `You left the exam window ${n} times, the limit for this exam.` }, 0);
        warningTimerRef.current = setTimeout(() => {
          setActiveWarning(null);
          autoSubmitRef.current?.();
        }, 2500);
      } else {
        showWarning(warning, 8000);
      }
      return;
    }

    // The risk score comes from the server (one scale for the whole app);
    // logProctorViolation refreshes it after the event is recorded.
    addLogEntry(`[Security] ${reason}`, 'warning');

    showWarning({ reason, hint: VIOLATION_HINTS[eventType], type: 'warning' }, 6000);

    if (!isCurrentlyFullscreen()) {
      const elem = document.documentElement || document.body;
      if (elem.requestFullscreen) elem.requestFullscreen().catch(() => {});
    }

    logProctorViolation(eventType, 0.6, {}, reason);
  };

  const logProctorViolation = async (eventType, confidence, metadata = {}, description = null) => {
    try {
      let screenshotUrl = null;
      const video = videoRef.current;
      // A snapshot of the camera goes with every alert, as evidence for the
      // teacher. Only once the camera has a picture (not a black frame).
      if (video && video.readyState >= 2 && video.videoWidth) {
        try {
          const scale = Math.min(1, 640 / video.videoWidth);
          const canvas = document.createElement('canvas');
          canvas.width = Math.round(video.videoWidth * scale);
          canvas.height = Math.round(video.videoHeight * scale);
          const ctx = canvas.getContext('2d');
          ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
          screenshotUrl = canvas.toDataURL('image/jpeg', 0.8);
        } catch (canvasErr) {
          console.error("Canvas screenshot capture error:", canvasErr);
        }
      }

      const token = sessionTokenRef.current || localStorage.getItem('session_token');
      if (!token) return;
      const payload = {
        session_token: token,
        event_type: eventType,
        confidence_score: confidence,
        screenshot_url: screenshotUrl,
        description: description,
        metadata: {
          exam_running: true,
          client_agent: navigator.userAgent,
          ...metadata
        }
      };

      proctorBufferService.queue(payload);
      const synced = await proctorBufferService.flush();
      if (synced > 0) {
        addLogEntry(`Buffered events synced (${synced})`, 'success');
      }
      try {
        const riskRes = await api.get(`/proctor/session-risk?session_token=${encodeURIComponent(token)}`);
        if (riskRes && riskRes.session_risk_score !== undefined) {
          setRiskScore(riskRes.session_risk_score);
        }
      } catch {}
    } catch (err) {
      console.error("Failed to queue proctor event:", err);
    }
  };




  // Periodically send frames to backend Vision AI analyzer
  const captureAndAnalyzeFrame = async () => {
    if (!videoRef.current || streamRef.current?.active === false) return;

    try {
      const canvas = document.createElement('canvas');
      canvas.width = 320;
      canvas.height = 240;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(videoRef.current, 0, 0, canvas.width, canvas.height);
      const dataUrl = canvas.toDataURL('image/jpeg');

      // Request API vision scan
      const res = await api.post('/proctor/analyze-frame', {
        session_token: sessionTokenRef.current,
        screenshot_url: dataUrl,
      });

      if (res && res.analysed) {
        setRiskScore(res.session_risk_score);
        
        let details = [];
        if (res.phone_detected) {
          details.push("Mobile phone usage");
          triggerViolation("Mobile phone detected inside proctor frame!", "phone_detected", 0.95);
        }
        if (res.looking_away) {
          details.push("Looking away");
          setProctorStatus(prev => ({ ...prev, gazeOk: false }));
          const now = Date.now();
          if (now - lastWarnRef.current >= PROCTOR_CFG.WARNING_COOLDOWN_MS) {
            lastWarnRef.current = now;
            logProctorViolation("looking_away", 0.85);
          }
        } else {
          setProctorStatus(prev => ({ ...prev, gazeOk: true }));
        }
        if (res.multiple_faces) {
          details.push("Multiple people");
          setProctorStatus(prev => ({ ...prev, faceCount: 2 }));
        }
        if (res.no_face) {
          details.push("No face visible");
          setProctorStatus(prev => ({ ...prev, faceVisible: false }));
        } else {
          setProctorStatus(prev => ({ ...prev, faceVisible: true }));
        }
        if (res.camera_blocked) {
          details.push("Camera obscured");
          setProctorStatus(prev => ({ ...prev, cameraOk: false }));
        } else {
          setProctorStatus(prev => ({ ...prev, cameraOk: true }));
        }

        if (details.length > 0) {
          addLogEntry(`[Vision AI] Alerts: ${details.join(', ')}`, 'warning');
        } else {
          addLogEntry("[Vision AI] Normal status verified.", 'success');
        }
      }
    } catch (err) {
      console.error("Frame analysis query failed:", err);
    }
  };

  // Returns true when the server accepted the answers.
  const syncAnswers = async (final = false) => {
    const activeExamId = localStorage.getItem('active_exam_id');
    const token = localStorage.getItem('session_token');
    if (!activeExamId || !token) return false;

    const answers = selectedAnswersRef.current;
    const questions = questionsDataRef.current;
    const answersList = Object.entries(answers).map(([qId, ansText]) => {
      const question = questions.find(q => String(q.id) === String(qId));
      let selectedOptionIdx = null;
      if (question && question.options) {
        try {
          const opts = typeof question.options === 'string'
            ? JSON.parse(question.options)
            : question.options;
          const idx = opts.indexOf(ansText);
          if (idx !== -1) {
            selectedOptionIdx = String(idx);
          }
        } catch (e) {
          console.error(e);
        }
      }

      return {
        question_id: parseInt(qId),
        answer_text: ansText,
        selected_option: selectedOptionIdx,
        answer_type: question ? question.question_type : "mcq",
        local_saved_at: new Date().toISOString(),
        word_count: typeof ansText === 'string' ? ansText.trim().split(/\s+/).filter(Boolean).length : 0,
        edit_count: 0,
        time_spent_seconds: 0
      };
    });

    try {
      await api.post(`/students/exams/${activeExamId}/sync-answers`, {
        session_token: token,
        answers: answersList,
        final_submission: final
      });
      return true;
    } catch (err) {
      console.error("Failed to sync answers:", err);
      // Already submitted (e.g. closed by the server at the deadline): nothing left to send.
      if (final && err?.status === 400 && /already submitted/i.test(err.message || '')) return true;
      return false;
    }
  };

  // Keep a local copy of every answer, then sync to the server after a short
  // pause so typing a written answer does not send a request per keystroke.
  useEffect(() => {
    if (!sessionToken || questionsData.length === 0) return;
    localStorage.setItem(`exam_answers_${sessionToken}`, JSON.stringify(selectedAnswers));
    if (Object.keys(selectedAnswers).length === 0) return;
    let cancelled = false;
    const t = setTimeout(async () => {
      setSaveState('saving');
      const ok = await syncAnswersRef.current?.(false);
      if (cancelled) return;
      setSaveState(ok ? 'synced' : 'local');
      if (ok) setLastSyncedAt(new Date());
    }, 1200);
    return () => { cancelled = true; clearTimeout(t); };
  }, [selectedAnswers, questionsData, sessionToken]);

  // Send whatever is waiting as soon as the connection comes back.
  useEffect(() => {
    const goOnline = async () => {
      setIsOnline(true);
      if (Object.keys(selectedAnswersRef.current).length === 0) return;
      setSaveState('saving');
      const ok = await syncAnswersRef.current?.(false);
      setSaveState(ok ? 'synced' : 'local');
      if (ok) setLastSyncedAt(new Date());
    };
    const goOffline = () => setIsOnline(false);
    window.addEventListener('online', goOnline);
    window.addEventListener('offline', goOffline);
    return () => {
      window.removeEventListener('online', goOnline);
      window.removeEventListener('offline', goOffline);
    };
  }, []);

  // Ask before closing or reloading the tab mid-exam. Answers are kept on
  // this device either way, but the timer keeps running.
  const examLoaded = questionsData.length > 0;
  // The teacher can watch and listen live; the header tells the student when.
  const liveShare = useLiveShare({ sessionToken, streamRef, enabled: examLoaded });
  useEffect(() => {
    if (!examLoaded) return;
    const onBeforeUnload = (e) => {
      if (submittingRef.current) return;
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [examLoaded]);

  // Ask the server every few seconds for this paper's time left and any
  // messages from the teacher, so extra time, a correction or the teacher
  // ending the exam reach the student without a reload.
  useEffect(() => {
    if (!sessionToken || !examLoaded) return;
    const examId = localStorage.getItem('active_exam_id');
    if (!examId) return;
    const seenKey = `exam_seen_messages_${sessionToken}`;
    let stopped = false;
    let endedShown = false;
    const note = (kind, text, key = `${kind}-${Date.now()}`) =>
      setTeacherNotes(prev => (prev.some(n => n.key === key) ? prev : [...prev, { key, kind, text }]));

    const check = async () => {
      let liveState;
      try {
        liveState = await api.get(`/students/exams/${examId}/live?session_token=${encodeURIComponent(sessionToken)}`);
      } catch {
        return; // offline or busy: the local timer keeps going
      }
      if (stopped || !liveState || submittingRef.current) return;

      const msgs = Array.isArray(liveState.messages) ? liveState.messages : [];
      setTeacherMessages(msgs);
      if (Array.isArray(liveState.questions)) {
        // A check that started before a question was sent must not hide it.
        setAsked(prev => (liveState.questions.length >= prev.length ? liveState.questions : prev));
      }
      let seen = [];
      try { seen = JSON.parse(localStorage.getItem(seenKey) || '[]'); } catch { seen = []; }
      const fresh = msgs.filter(m => !seen.includes(m.id));
      fresh.forEach(m => note(m.reply_to_id ? 'reply' : 'message', m.text, `message-${m.id}`));
      if (fresh.length) localStorage.setItem(seenKey, JSON.stringify([...seen, ...fresh.map(m => m.id)]));

      const serverDeadline = Date.now() + liveState.time_remaining_seconds * 1000;
      const current = deadlineRef.current;
      if (liveState.time_remaining_seconds <= 0) {
        if (liveState.ended_by_teacher && !endedShown) {
          endedShown = true;
          note('ended', 'Your teacher has ended the exam. Your answers are being submitted.', 'ended');
        }
        deadlineRef.current = Date.now(); // the countdown submits the paper
      } else if (current && Math.abs(serverDeadline - current) > 5000) {
        const gained = Math.round((serverDeadline - current) / 60000);
        deadlineRef.current = serverDeadline;
        localStorage.setItem(`exam_deadline_${sessionToken}`, String(serverDeadline));
        setTimeRemaining(liveState.time_remaining_seconds);
        if (gained >= 1) note('time', `Your teacher gave you ${gained} more minute${gained === 1 ? '' : 's'}.`);
      }
    };

    const first = setTimeout(check, 2000);
    const id = setInterval(check, 10000);
    return () => { stopped = true; clearTimeout(first); clearInterval(id); };
  }, [sessionToken, examLoaded]);

  // Single submit path for manual submit, timer expiry and the 5-strike rule.
  const submitExam = async (auto) => {
    if (submittingRef.current) return;
    submittingRef.current = true;
    try { cleanupWebcam(); } catch { /* camera already stopped */ }
    try { await proctorBufferService.flush(); } catch { /* buffered events retry later */ }

    let ok = false;
    for (let attempt = 0; attempt < 3 && !ok; attempt++) {
      if (attempt > 0) await new Promise(r => setTimeout(r, 1500 * attempt));
      ok = await syncAnswers(true);
    }

    const params = new URLSearchParams();
    if (auto) params.set('auto', 'true');
    if (!ok) {
      // Answers stay saved on this device; reopening the exam resumes the
      // same session so the student can submit once they are back online.
      params.set('sync', 'failed');
      submittingRef.current = false;
    } else {
      const token = localStorage.getItem('session_token');
      if (token) {
        localStorage.removeItem(`exam_answers_${token}`);
        localStorage.removeItem(`exam_deadline_${token}`);
        localStorage.removeItem(`exam_warning_count_${token}`);
        localStorage.removeItem(`exam_flags_${token}`);
      }
      localStorage.removeItem('offline_package');
    }
    const qs = params.toString();
    navigate(`/student/exams/submission${qs ? `?${qs}` : ''}`);
  };

  const autoSubmitExam = () => submitExam(true);
  const handleManualSubmit = () => submitExam(false);
  const autoSubmitRef = useRef(null);
  useEffect(() => {
    autoSubmitRef.current = autoSubmitExam;
    syncAnswersRef.current = syncAnswers;
  });

  const currentQuestion = questionsData[current - 1] || null;

  const currentOptions = useMemo(() => {
    if (!currentQuestion || !currentQuestion.options) return [];
    try {
      return typeof currentQuestion.options === 'string'
        ? JSON.parse(currentQuestion.options)
        : currentQuestion.options;
    } catch (e) {
      console.error("Failed to parse options for question:", e);
      return [];
    }
  }, [currentQuestion]);

  const handleSelectOption = (opt) => {
    if (!currentQuestion) return;
    setSaveState('pending');
    setSelectedAnswers(prev => ({
      ...prev,
      [currentQuestion.id]: opt
    }));
  };

  const handleTextAnswer = (text) => {
    if (!currentQuestion) return;
    setSaveState('pending');
    setSelectedAnswers(prev => {
      const next = { ...prev };
      if (text.trim() === '') delete next[currentQuestion.id];
      else next[currentQuestion.id] = text;
      return next;
    });
  };

  const toggleFlag = () => {
    if (!currentQuestion) return;
    setFlagged(prev => {
      const next = { ...prev };
      if (next[currentQuestion.id]) delete next[currentQuestion.id];
      else next[currentQuestion.id] = true;
      if (sessionToken) localStorage.setItem(`exam_flags_${sessionToken}`, JSON.stringify(next));
      return next;
    });
  };

  const isMcq = currentQuestion?.question_type === 'mcq' || currentOptions.length > 0;
  const answeredCount = questionsData.filter(q => selectedAnswers[q.id] !== undefined).length;
  const flaggedCount = questionsData.filter(q => flagged[q.id]).length;
  const unansweredCount = questionsData.length - answeredCount;
  const lowTime = timeRemaining != null && timeRemaining <= 300;

  const saveLabel = (() => {
    if (!isOnline || saveState === 'local') return { icon: 'cloud_off', text: 'Saved on this device', tone: 'text-warning' };
    if (saveState === 'pending' || saveState === 'saving') return { icon: 'sync', text: 'Saving...', tone: 'text-on-surface-variant' };
    if (saveState === 'synced' && lastSyncedAt) {
      return {
        icon: 'cloud_done',
        text: `Saved ${lastSyncedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`,
        tone: 'text-on-tertiary-container',
      };
    }
    return { icon: 'save', text: 'Answers save automatically', tone: 'text-on-surface-variant' };
  })();

  // The warning that ends the exam (violation or tab switch limit reached).
  const warningFinal = activeWarning?.type === 'violation' && activeWarning.count >= activeWarning.max;

  const faceAlertText = faceAlert && (faceAlert.type === 'no_face'
    ? (faceAlert.level === 'violation'
        ? `Face not detected for ${faceAlert.duration}s`
        : 'Your face is not clearly visible. Adjust your position or lighting.')
    : (faceAlert.level === 'violation'
        ? `Multiple faces detected for ${faceAlert.duration}s`
        : 'More than one face is in view. Make sure you are alone in the camera frame.'));
  const gazeAlertText = gazeAlert && (gazeAlert.level === 'violation'
    ? `Please look at the exam screen. (${gazeAlert.duration}s)`
    : 'Please look at the exam screen.');

  // Color mappings based on risk
  const getRiskColor = (score) => {
    if (score < 30) return 'text-on-tertiary-container bg-tertiary-fixed';
    if (score < 60) return 'text-warning bg-warning/20 border border-warning/30';
    return 'text-error bg-error/20 border border-error/30 animate-pulse';
  };

  if (errorState) {
    return (
      <div className="min-h-screen bg-surface flex items-center justify-center font-sans">
        <div className="text-center space-y-md w-full max-w-md mx-auto p-md">
          <div className="w-16 h-16 mx-auto rounded-full bg-error-container flex items-center justify-center">
            <Icon name="error_outline" className="text-error text-[32px]" fill />
          </div>
          <h2 className="text-headline-sm font-bold text-error">Could not load the exam</h2>
          <p className="text-on-surface-variant">{errorState}</p>
          <div className="flex flex-wrap justify-center gap-sm">
            {/security check/i.test(errorState) && (
              <button onClick={() => navigate('/student/exams/security-check')} className="inline-flex h-11 px-lg items-center bg-primary text-on-primary rounded-lg font-bold hover:opacity-90 gap-xs">
                <Icon name="verified_user" /> Go to security check
              </button>
            )}
            <button onClick={() => navigate('/student/exams')} className="inline-flex h-11 px-lg items-center border border-outline-variant rounded-lg font-bold hover:bg-surface-container-low gap-xs">
              <Icon name="arrow_back" /> Back to my exams
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (questionsData.length === 0) {
    return (
      <div className="min-h-screen bg-surface flex items-center justify-center font-sans">
        <div className="text-center space-y-md">
          <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-on-surface-variant font-medium">Loading secure exam interface...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="bg-surface text-on-surface lg:overflow-hidden min-h-screen relative">
      {/* Fullscreen Lockdown Shield (only if required by exam) */}
      {proctorConfig.fullscreen && !isFullscreen && (
        <div className="fixed inset-0 bg-black/90 backdrop-blur-md z-50 flex items-center justify-center p-md">
          <div role="alertdialog" aria-modal="true" aria-labelledby="fullscreen-title" className="max-w-[32rem] w-full bg-surface-container-lowest rounded-3xl border border-outline-variant p-lg text-center shadow-2xl space-y-md">
            <Icon name="fullscreen" className="text-primary text-[56px]" />
            <h2 id="fullscreen-title" className="text-headline-lg font-bold text-primary">Fullscreen needed</h2>
            <p className="text-on-surface-variant text-sm">
              This exam runs in fullscreen. Your answers and the timer are unchanged; leaving fullscreen is recorded for your teacher.
            </p>
            <button 
              onClick={requestFullscreen}
              className="w-full py-md px-lg bg-primary text-on-primary font-bold rounded-xl hover:opacity-90 flex items-center justify-center gap-xs shadow-lg transition-transform hover:scale-105 cursor-pointer"
            >
              <Icon name="fullscreen" /> Return to fullscreen
            </button>
          </div>
        </div>
      )}

      {/* Warning Modal */}
      {activeWarning && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 backdrop-blur-sm p-md">
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="warning-title"
            aria-describedby="warning-body"
            className="bg-surface-container-lowest rounded-3xl border border-outline-variant p-lg max-w-lg w-full shadow-2xl text-center space-y-md"
          >
            <div className={`w-14 h-14 mx-auto rounded-full flex items-center justify-center ${activeWarning.type === 'violation' ? 'bg-error/20' : 'bg-warning/20'}`}>
              <Icon
                name={warningFinal ? 'gavel' : 'warning'}
                className={`text-[32px] ${activeWarning.type === 'violation' ? 'text-error' : 'text-warning'}`}
                fill
              />
            </div>
            <div id="warning-body">
              <h2 id="warning-title" className={`text-headline-sm font-bold ${activeWarning.type === 'violation' ? 'text-error' : 'text-on-surface'}`}>
                {activeWarning.type === 'violation'
                  ? (warningFinal ? 'Exam submitted' : `${activeWarning.kind === 'tab' ? 'Tab switch' : 'Violation'} ${activeWarning.count} of ${activeWarning.max}`)
                  : 'Heads up'}
              </h2>
              <p className="text-on-surface mt-xs">{activeWarning.reason}</p>
              {activeWarning.hint && !warningFinal && (
                <p className="text-on-surface-variant text-label-md mt-xs">{activeWarning.hint}</p>
              )}
            </div>
            {activeWarning.type === 'violation' ? (
              <>
                <div className="flex items-center justify-center gap-xs" aria-hidden="true">
                  {Array.from({ length: Math.min(activeWarning.max, 10) }, (_, k) => k + 1).map(i => (
                    <div
                      key={i}
                      className={`w-8 h-8 rounded-full flex items-center justify-center text-label-md font-bold border-2 ${
                        i <= activeWarning.count
                          ? 'bg-error text-white border-error'
                          : 'bg-surface-container-high text-on-surface-variant border-outline-variant'
                      }`}
                    >
                      {i}
                    </div>
                  ))}
                </div>
                <p className="text-label-md text-on-surface-variant">
                  {warningFinal
                    ? `You reached the limit of ${activeWarning.max} ${activeWarning.kind === 'tab' ? 'tab switches' : 'violations'}, so your answers are being submitted now.`
                    : `${activeWarning.max - activeWarning.count} more and your exam is submitted automatically. Your answers so far are saved.`}
                </p>
              </>
            ) : (
              <p className="text-label-md text-on-surface-variant">
                This is recorded for your teacher but is not a violation by itself.
              </p>
            )}
            {!warningFinal && (
              <button
                autoFocus
                onClick={() => { clearTimeout(warningTimerRef.current); setActiveWarning(null); }}
                className="h-11 px-lg bg-primary text-on-primary rounded-lg font-bold hover:opacity-90 cursor-pointer"
              >
                I understand
              </button>
            )}
          </div>
        </div>
      )}

      {/* Submit confirmation */}
      {confirmingSubmit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-md">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="submit-title"
            className="bg-surface-container-lowest rounded-3xl border border-outline-variant p-lg max-w-md w-full shadow-2xl space-y-md"
          >
            <h2 id="submit-title" className="text-headline-sm font-bold text-primary">Submit your exam?</h2>
            <dl className="grid grid-cols-3 gap-sm text-center">
              <div className="p-sm rounded-lg bg-surface-container-low">
                <dt className="text-label-sm text-on-surface-variant">Answered</dt>
                <dd className="text-headline-sm font-bold">{answeredCount}</dd>
              </div>
              <div className={`p-sm rounded-lg ${unansweredCount > 0 ? 'bg-warning/15' : 'bg-surface-container-low'}`}>
                <dt className="text-label-sm text-on-surface-variant">Unanswered</dt>
                <dd className="text-headline-sm font-bold">{unansweredCount}</dd>
              </div>
              <div className={`p-sm rounded-lg ${flaggedCount > 0 ? 'bg-secondary-fixed/40' : 'bg-surface-container-low'}`}>
                <dt className="text-label-sm text-on-surface-variant">Flagged</dt>
                <dd className="text-headline-sm font-bold">{flaggedCount}</dd>
              </div>
            </dl>
            <p className="text-on-surface-variant text-label-md">
              {unansweredCount > 0 || flaggedCount > 0
                ? 'You still have time left. Once you submit, you cannot change your answers.'
                : 'Once you submit, you cannot change your answers.'}
            </p>
            <div className="flex flex-col-reverse sm:flex-row gap-sm">
              <button
                autoFocus
                onClick={() => setConfirmingSubmit(false)}
                className="flex-1 h-11 border border-outline-variant rounded-lg font-bold hover:bg-surface-container-low cursor-pointer"
              >
                Keep working
              </button>
              <button
                onClick={() => { setConfirmingSubmit(false); handleManualSubmit(); }}
                className="flex-1 h-11 bg-error text-on-error rounded-lg font-bold hover:opacity-90 cursor-pointer"
              >
                Submit exam
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="fixed top-0 left-0 w-full h-[4px] bg-outline-variant z-50">
        <div className="h-full bg-secondary-container" style={{ width: `${(answeredCount / questionsData.length) * 100}%` }} />
      </div>

      <header className="min-h-16 flex flex-wrap gap-y-xs justify-between items-center px-gutter py-xs bg-surface border-b border-outline-variant z-35 relative">
        <div className="flex items-center gap-sm min-w-0">
          <div className="hidden sm:flex items-center gap-xs px-base py-xs bg-tertiary-fixed rounded-full">
            <Icon name="fiber_manual_record" className="text-on-tertiary-fixed-variant text-[16px] motion-safe:animate-pulse" fill />
            <span className="text-label-sm text-on-tertiary-fixed-variant tracking-wider font-bold">Exam in progress</span>
          </div>
          {liveShare.watchers > 0 && (
            <div className="flex items-center gap-xs px-base py-xs rounded-full bg-secondary-fixed text-on-secondary-fixed" role="status" title="Your teacher is watching the live camera for this exam.">
              <Icon name={liveShare.video ? 'videocam' : 'mic'} className="text-[16px]" fill />
              <span className="text-label-sm font-bold">
                {liveShare.video && liveShare.audio ? 'Your teacher can see and hear you'
                  : liveShare.video ? 'Your teacher can see you' : 'Your teacher can hear you'}
              </span>
            </div>
          )}
          <div className="hidden sm:block h-6 w-px bg-outline-variant mx-xs" />
          <div className="flex flex-col min-w-0">
            <span className="text-label-md font-bold truncate">{exam?.title || 'Skillo exam'}</span>
            <span className={`text-label-sm inline-flex items-center gap-xs ${saveLabel.tone}`} role="status" aria-live="polite">
              <Icon name={saveLabel.icon} className="text-[16px]" />
              {saveLabel.text}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-md sm:gap-lg">
          <div className="flex flex-col items-center">
            <span className="text-label-sm text-on-surface-variant">Time left</span>
            <span
              role="timer"
              aria-label={`Time left ${time}`}
              className={`text-headline-sm font-bold font-mono ${lowTime ? 'text-error' : 'text-secondary'}`}
            >
              {time}
            </span>
          </div>
          <div
            title="Violations so far. At 5 the exam is submitted automatically."
            aria-label={`${warningCount} of 5 violations`}
            className={`flex items-center gap-xs px-sm py-xs rounded-full border-2 font-bold ${
              warningCount >= 3
                ? 'bg-error/20 text-error border-error'
                : warningCount >= 1
                  ? 'bg-warning/20 text-warning border-warning'
                  : 'bg-surface-container-high text-on-surface-variant border-outline-variant'
            }`}
          >
            <Icon name="warning" className="text-sm" fill />
            <span className="text-label-sm tracking-wider">{warningCount}/5</span>
          </div>
          <div className="hidden md:flex items-center gap-sm bg-surface-container-low px-md py-xs rounded-lg border border-outline-variant">
            <div className="flex flex-col items-end">
              <span className="text-label-md font-bold">{user?.name || 'Student'}</span>
              {user?.email && <span className="text-label-sm text-on-surface-variant">{user.email}</span>}
            </div>
            <div className="w-10 h-10 rounded-full bg-primary-container flex items-center justify-center text-on-primary font-bold" aria-hidden="true">
              {(user?.name || 'S').split(' ').map(n => n[0]).join('').substring(0, 2).toUpperCase()}
            </div>
          </div>
        </div>
      </header>

      {teacherNotes.length > 0 && (
        <div className="fixed top-20 right-4 z-50 w-[min(28rem,calc(100vw-2rem))] space-y-xs" aria-live="assertive">
          {teacherNotes.map(n => (
            <div key={n.key} role="alert" className="flex items-start gap-sm rounded-xl border-2 border-secondary-container bg-surface p-md shadow-lg">
              <Icon name={n.kind === 'message' ? 'campaign' : n.kind === 'reply' ? 'reply' : n.kind === 'time' ? 'more_time' : 'timer_off'} className="text-secondary text-[22px] shrink-0" />
              <div className="flex-1 min-w-0">
                <p className="text-label-sm font-bold text-on-surface-variant">{n.kind === 'message' ? 'Message from your teacher' : n.kind === 'reply' ? 'Your teacher answered your question' : 'From your teacher'}</p>
                <p className="text-body-md text-on-surface break-words">{n.text}</p>
              </div>
              {n.kind !== 'ended' && (
                <button type="button" onClick={() => setTeacherNotes(prev => prev.filter(x => x.key !== n.key))} className="text-label-md font-bold text-secondary shrink-0 px-xs">
                  Got it
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      <main className="lockdown-layout">
        {/* Questions Grid Navigation */}
        <aside className="bg-surface-container-low p-md border-r border-outline-variant flex flex-col gap-md overflow-y-auto custom-scrollbar">
          <div className="flex justify-between items-center">
            <h2 className="text-headline-sm font-bold text-primary">Questions</h2>
            <span className="px-sm py-xs bg-surface-container-highest rounded text-label-sm font-bold">
              {answeredCount} / {questionsData.length}
            </span>
          </div>
          <nav aria-label="Questions" className="grid grid-cols-6 sm:grid-cols-10 lg:grid-cols-4 gap-sm">
            {questionsData.map((q, idx) => {
              const answered = selectedAnswers[q.id] !== undefined;
              const isFlagged = !!flagged[q.id];
              return (
                <button
                  key={q.id}
                  onClick={() => setCurrent(idx + 1)}
                  aria-current={(idx + 1) === current ? 'step' : undefined}
                  aria-label={`Question ${idx + 1}, ${answered ? 'answered' : 'not answered'}${isFlagged ? ', flagged for review' : ''}`}
                  className={`relative aspect-square rounded-lg font-bold text-label-md transition-colors ${
                    (idx + 1) === current
                      ? 'bg-primary text-on-primary ring-2 ring-primary-container'
                      : answered
                        ? 'bg-tertiary-fixed text-on-tertiary-container border border-on-tertiary-container/30'
                        : 'bg-surface-container-highest text-on-surface-variant hover:bg-outline-variant'
                  }`}
                >
                  {String(idx + 1).padStart(2, '0')}
                  {isFlagged && (
                    <Icon name="flag" className="absolute -top-1 -right-1 text-[16px] text-secondary bg-surface rounded-full" fill />
                  )}
                </button>
              );
            })}
          </nav>
          <ul className="flex flex-wrap gap-x-md gap-y-xs text-label-sm text-on-surface-variant" aria-hidden="true">
            <li className="flex items-center gap-xs"><span className="w-3 h-3 rounded bg-tertiary-fixed border border-on-tertiary-container/30" /> Answered</li>
            <li className="flex items-center gap-xs"><span className="w-3 h-3 rounded bg-surface-container-highest" /> Not answered</li>
            <li className="flex items-center gap-xs"><Icon name="flag" className="text-[14px] text-secondary" fill /> Flagged</li>
          </ul>
          {teacherMessages.length > 0 && (
            <section aria-label="Messages from your teacher" className="rounded-lg border border-outline-variant bg-surface p-sm">
              <h3 className="text-label-md font-bold text-primary flex items-center gap-xs mb-xs">
                <Icon name="campaign" className="text-[18px] text-secondary" />Messages from your teacher
              </h3>
              <ul className="space-y-xs">
                {teacherMessages.map(m => (
                  <li key={m.id} className="text-label-md text-on-surface break-words">{m.text}</li>
                ))}
              </ul>
            </section>
          )}
        </aside>

        {/* Content Question Area */}
        <section className="p-gutter overflow-y-auto custom-scrollbar">
          <div className="max-w-4xl mx-auto bg-surface-container-lowest rounded-2xl border border-outline-variant p-gutter shadow-sm">
            {(faceAlertText || gazeAlertText) && (
              <div className="lg:hidden mb-md space-y-xs" role="status" aria-live="polite">
                {faceAlertText && <p className="rounded-lg border border-warning/30 bg-warning/10 text-warning p-sm text-label-md font-bold">{faceAlertText}</p>}
                {gazeAlertText && <p className="rounded-lg border border-warning/30 bg-warning/10 text-warning p-sm text-label-md font-bold">{gazeAlertText}</p>}
              </div>
            )}
            <div className="flex flex-wrap gap-sm justify-between items-center mb-md">
              <span className="text-label-md text-on-surface-variant font-bold">Question {current} of {questionsData.length}</span>
              <div className="flex flex-wrap items-center gap-sm">
                {currentQuestion?.marks != null && (
                  <span className="text-label-sm text-on-surface-variant">{currentQuestion.marks} mark{currentQuestion.marks === 1 ? '' : 's'}</span>
                )}
                <span className="px-sm py-xs rounded bg-secondary-fixed text-on-secondary-container text-label-sm font-bold">
                  {({ mcq: 'Multiple choice', short_answer: 'Short answer', long_answer: 'Long answer' })[currentQuestion?.question_type] || 'Multiple choice'}
                </span>
                <button
                  onClick={toggleFlag}
                  aria-pressed={!!flagged[currentQuestion?.id]}
                  className={`inline-flex items-center gap-xs px-sm py-xs rounded-lg border text-label-sm font-bold cursor-pointer ${
                    flagged[currentQuestion?.id]
                      ? 'border-secondary bg-secondary-fixed/40 text-on-secondary-container'
                      : 'border-outline-variant text-on-surface-variant hover:bg-surface-container-low'
                  }`}
                >
                  <Icon name="flag" className="text-[16px]" fill={!!flagged[currentQuestion?.id]} />
                  {flagged[currentQuestion?.id] ? 'Flagged' : 'Flag for review'}
                </button>
                <button
                  type="button"
                  onClick={() => setAsking(a => !a)}
                  aria-expanded={asking}
                  aria-controls="ask-teacher"
                  className="inline-flex items-center gap-xs px-sm py-xs rounded-lg border border-outline-variant text-label-sm font-bold text-on-surface-variant hover:bg-surface-container-low cursor-pointer"
                >
                  <Icon name="contact_support" className="text-[16px]" />
                  Ask the teacher
                </button>
                <div role="group" aria-label="Text size" className="inline-flex rounded-lg border border-outline-variant divide-x divide-outline-variant overflow-hidden">
                  <button
                    type="button" aria-label="Smaller text" title="Smaller text" disabled={textSize.atSmallest}
                    onClick={textSize.smaller}
                    className="min-w-9 px-xs py-xs text-label-sm font-bold text-on-surface-variant hover:bg-surface-container-low disabled:opacity-40 cursor-pointer disabled:cursor-default"
                  >
                    A−
                  </button>
                  <button
                    type="button" aria-label="Larger text" title="Larger text" disabled={textSize.atLargest}
                    onClick={textSize.larger}
                    className="min-w-9 px-xs py-xs text-label-sm font-bold text-on-surface-variant hover:bg-surface-container-low disabled:opacity-40 cursor-pointer disabled:cursor-default"
                  >
                    A+
                  </button>
                </div>
              </div>
            </div>

            {asking && (
              <AskTeacher
                examId={exam?.id}
                sessionToken={sessionToken}
                question={currentQuestion}
                number={current}
                numberOf={(id) => (id ? questionsData.findIndex(q => q.id === id) + 1 : 0)}
                asked={asked}
                onAsked={setAsked}
                text={askText}
                setText={setAskText}
                onClose={() => setAsking(false)}
              />
            )}
            
            {/* zoom scales the question, options and answer box together */}
            <div style={{ zoom: textSize.scale }}>
            <h1 className="text-headline-md text-primary font-bold mb-md break-words">
              {currentQuestion?.question_text || currentQuestion?.text}
            </h1>
            
            {!isMcq && (
              <div className="space-y-xs">
                <label htmlFor={`answer-${currentQuestion?.id}`} className="text-label-md font-bold text-on-surface-variant">
                  Your answer
                </label>
                <textarea
                  id={`answer-${currentQuestion?.id}`}
                  key={currentQuestion?.id}
                  value={selectedAnswers[currentQuestion?.id] || ''}
                  onChange={(e) => handleTextAnswer(e.target.value)}
                  rows={currentQuestion?.question_type === 'long_answer' ? 12 : 4}
                  placeholder="Type your answer here. It is saved automatically."
                  spellCheck={false}
                  className="w-full p-md rounded-xl border border-outline-variant bg-surface text-on-surface focus:border-secondary focus:outline-none resize-y"
                />
                <p className="text-label-sm text-on-surface-variant text-right">
                  {(selectedAnswers[currentQuestion?.id] || '').trim().split(/\s+/).filter(Boolean).length} words
                </p>
              </div>
            )}

            <div className="space-y-sm" role={isMcq ? 'radiogroup' : undefined} aria-label={isMcq ? 'Answer options' : undefined}>
              {currentOptions.map((opt) => (
                <button
                  key={opt}
                  role="radio"
                  aria-checked={selectedAnswers[currentQuestion?.id] === opt}
                  onClick={() => handleSelectOption(opt)}
                  className={`w-full text-left p-md rounded-xl border-2 transition-colors flex items-center gap-sm ${
                    selectedAnswers[currentQuestion?.id] === opt
                      ? 'border-secondary bg-secondary-fixed/30 font-bold'
                      : 'border-outline-variant bg-surface hover:border-secondary hover:bg-secondary-fixed/10'
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`w-5 h-5 shrink-0 rounded-full border-2 flex items-center justify-center ${
                      selectedAnswers[currentQuestion?.id] === opt ? 'border-secondary' : 'border-outline'
                    }`}
                  >
                    {selectedAnswers[currentQuestion?.id] === opt && <span className="w-2.5 h-2.5 rounded-full bg-secondary" />}
                  </span>
                  <span className="min-w-0 break-words">{opt}</span>
                </button>
              ))}
            </div>
            </div>
            
            <div className="flex justify-between gap-sm mt-lg">
              <button 
                onClick={() => setCurrent(Math.max(1, current - 1))} 
                disabled={current === 1}
                className="flex-1 sm:flex-none px-md sm:px-lg py-sm border border-outline-variant rounded-lg font-bold hover:bg-surface-container-low cursor-pointer disabled:opacity-50"
              >
                Previous
              </button>
              <button 
                onClick={() => setCurrent(Math.min(questionsData.length, current + 1))} 
                disabled={current === questionsData.length}
                className="flex-1 sm:flex-none px-md sm:px-lg py-sm bg-primary text-on-primary rounded-lg font-bold hover:opacity-90 cursor-pointer disabled:opacity-50"
              >
                Next
              </button>
            </div>
            <button
              onClick={() => setConfirmingSubmit(true)}
              className="lg:hidden w-full mt-md h-12 bg-error text-on-error rounded-lg flex items-center justify-center font-bold gap-xs cursor-pointer hover:opacity-90"
            >
              Submit exam <Icon name="send" />
            </button>
          </div>
        </section>

        {/* Proctor Live Monitor Panel */}
        <aside className="bg-surface-container-low p-md border-l border-outline-variant hidden lg:flex flex-col gap-md overflow-y-auto custom-scrollbar">
          {/* Live Feed Container */}
          <div className="card border overflow-hidden relative aspect-video bg-black shadow-md">
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              className={`w-full h-full object-cover transform -scale-x-100 opacity-80 ${cameraStatus === 'active' ? 'block' : 'hidden'}`}
            />
            {cameraStatus === 'not_used' ? (
              <div className="absolute inset-0 flex flex-col items-center justify-center text-white p-sm text-center">
                <Icon name="videocam_off" className="text-white/70 mb-2" />
                <span className="text-[11px] font-bold text-white/80">Camera not used for this exam</span>
              </div>
            ) : cameraStatus !== 'active' && (
              <div className="absolute inset-0 flex flex-col items-center justify-center text-white p-sm text-center">
                <Icon name="videocam_off" className="text-error mb-2" />
                <span className="text-[10px] font-bold text-error">
                  {cameraStatus === 'permission_denied' ? 'Camera blocked. Allow camera access in your browser.' : 'Connecting to webcam...'}
                </span>
              </div>
            )}
            <div className="absolute top-2 left-2 flex items-center gap-xs bg-black/60 px-xs py-0.5 rounded text-[8px] text-white">
              <div className={`w-1.5 h-1.5 rounded-full ${cameraStatus === 'active' ? 'bg-primary-container animate-pulse' : 'bg-error'}`} />
              PROCTOR MONITOR
            </div>
            <div className="absolute inset-0 pointer-events-none">
              {/* Gaze direction crosshair – shows smoothed gaze offset from center */}
              <div
                className="absolute w-3 h-3 border-2 border-primary-container rounded-full"
                style={{
                  left: `calc(50% + ${(smoothedPosRef.current.x - 0.5) * 100}% - 6px)`,
                  top: `calc(50% + ${(smoothedPosRef.current.y - 0.5) * 100}% - 6px)`,
                  transition: 'left 0.1s ease, top 0.1s ease',
                }}
              />
              <div className="absolute top-1/2 left-1/2 w-0.5 h-full bg-white/10 -translate-x-1/2 -translate-y-1/2" />
              <div className="absolute top-1/2 left-1/2 w-full h-0.5 bg-white/10 -translate-x-1/2 -translate-y-1/2" />
            </div>
          </div>

          {/* Non-blocking alerts */}
          {faceAlert && (
            <div role="status" className={`rounded-xl border p-md text-sm font-medium ${
              faceAlert.level === 'violation'
                ? 'bg-error/10 border-error/30 text-error'
                : 'bg-warning/10 border-warning/30 text-warning'
            }`}>
              <div className="flex items-center gap-xs">
                <Icon name={faceAlert.level === 'violation' ? 'gavel' : 'warning'} className="text-base" fill />
                <span className="font-bold text-label-sm">{faceAlertText}</span>
              </div>
            </div>
          )}
          {gazeAlert && (
            <div role="status" className={`rounded-xl border p-md text-sm font-medium ${
              gazeAlert.level === 'violation'
                ? 'bg-error/10 border-error/30 text-error'
                : 'bg-warning/10 border-warning/30 text-warning'
            }`}>
              <div className="flex items-center gap-xs">
                <Icon name={gazeAlert.level === 'violation' ? 'gavel' : 'warning'} className="text-base" fill />
                <span className="font-bold text-label-sm">{gazeAlertText}</span>
              </div>
            </div>
          )}

          {/* Verification Indicators */}
          <div className="bg-surface-container-lowest rounded-xl border border-outline-variant p-md space-y-xs">
            <div className="flex justify-between items-center mb-xs border-b pb-xs">
              <h3 className="text-label-md text-primary font-bold">Proctoring status</h3>
              <span className={`pill font-mono font-bold ${getRiskColor(riskScore)}`}>
                {riskScore}% Risk
              </span>
            </div>
            
            {proctorConfig.camera && (
              <>
                <Status label="Face visible" ok={proctorStatus.faceVisible} />
                <Status label="Single candidate" ok={proctorStatus.faceCount === 1} />
                <Status label="Eye gaze lock" ok={proctorStatus.gazeOk} />
                <div className="flex items-center justify-between py-xs">
                  <span className="text-label-xs text-on-surface-variant">Gaze offset</span>
                  <span className="text-[9px] font-mono text-on-surface-variant">
                    {((smoothedPosRef.current.x - 0.5) * 100).toFixed(0)}% / {((smoothedPosRef.current.y - 0.5) * 100).toFixed(0)}%
                    <span className={`ml-xs ${gazeAwayRef.current ? 'text-error' : 'text-on-tertiary-container'}`}>
                      {gazeAwayRef.current ? 'AWAY' : 'OK'}
                    </span>
                  </span>
                </div>
              </>
            )}
            <Status label="Tab locked focus" ok={proctorStatus.tabLocked} />
            {proctorConfig.tabLimit > 0 && (
              <div className="flex items-center justify-between py-xs">
                <span className="text-label-xs text-on-surface-variant">Tab switches</span>
                <span className="text-label-xs font-bold text-on-surface">{tabSwitches} of {proctorConfig.tabLimit}</span>
              </div>
            )}
            <Status label="Fullscreen locked" ok={proctorStatus.fullscreenOk} />
          </div>

          {/* Security Log */}
          <div className="flex-1 flex flex-col min-h-[140px] bg-surface-container-lowest rounded-xl border border-outline-variant p-md">
            <h4 className="text-label-sm font-bold text-on-surface-variant mb-xs tracking-wider uppercase">Security Logs</h4>
            <div className="flex-1 overflow-y-auto text-[10px] font-mono space-y-base custom-scrollbar pr-xs">
              {logs.length === 0 ? (
                <p className="text-on-surface-variant italic">No security incidents logged. Session clean.</p>
              ) : (
                logs.map((log, idx) => (
                  <div key={idx} className={`leading-tight border-b border-surface-container-high pb-xs ${
                    log.type === 'error' ? 'text-error font-bold' : log.type === 'warning' ? 'text-secondary' : 'text-primary'
                  }`}>
                    [{log.time}] {log.text}
                  </div>
                ))
              )}
            </div>
          </div>

          <button
            onClick={() => setConfirmingSubmit(true)}
            className="h-12 bg-error text-on-error rounded-lg flex items-center justify-center font-bold gap-xs cursor-pointer hover:opacity-90"
          >
            Submit exam <Icon name="send" />
          </button>
        </aside>
      </main>
    </div>
  );
}

// What the student can do about each alert, shown under the warning.
const VIOLATION_HINTS = {
  fullscreen_exit: 'Go back to fullscreen to keep working.',
  tab_switch: 'Stay on this window until you submit. Other tabs and apps are not allowed.',
  right_click: 'Nothing you wrote was lost. You can keep going.',
  copy_paste: 'Type your answers directly. Nothing you wrote was lost.',
  no_face_detected: 'Sit facing the camera, with your face in good light.',
  multiple_faces_detected: 'Make sure only you are in view of the camera.',
  phone_detected: 'Put your phone away, out of view of the camera.',
  devtools_opened: 'Developer tools are not allowed during the exam.',
  high_risk: 'Several alerts came in a short time. Keep your face in view and stay on this window.',
};

function Status({ label, ok }) {
  return (
    <div className="flex items-center justify-between py-xs border-b border-surface-container/20">
      <span className="text-label-sm text-on-surface-variant">{label}</span>
      <div className="flex items-center gap-xs">
        <span className={`text-[10px] font-bold uppercase ${ok ? 'text-on-tertiary-container' : 'text-error'}`}>
          {ok ? 'OK' : 'Check'}
        </span>
        <Icon name={ok ? 'check_circle' : 'warning'} className={ok ? 'text-on-tertiary-container text-sm' : 'text-error text-sm'} fill />
      </div>
    </div>
  );
}
