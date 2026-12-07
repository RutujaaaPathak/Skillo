import { useState, useRef, useCallback, useEffect } from 'react';

// COCO-SSD class names. 'tv' was dropped: a TV or monitor behind the student
// is not something they can read from, and it caused false alarms.
const PROHIBITED_CLASSES = ['cell phone', 'laptop'];
const MIN_SCORE = 0.6;
// Object detection is heavier than face tracking: twice a second is enough.
const DETECT_INTERVAL_MS = 500;
// An object counts only when seen in at least 3 of the last 5 checks, so a
// single misread frame (a dark wallet, a remote) does not raise an alarm.
const WINDOW = 5;
const REQUIRED_HITS = 3;

function loadCocoSsdModel() {
  return import('@tensorflow/tfjs').then(() => import('@tensorflow-models/coco-ssd')).then(m => m.load({ base: 'lite_mobilenet_v2' }));
}

// enabled=false skips loading the model (a large download) when the exam
// does not use the camera or phone detection.
export function useObjectDetection(videoRef, enabled = true) {
  const [prohibitedObjects, setProhibitedObjects] = useState([]);
  const [modelLoaded, setModelLoaded] = useState(false);
  const [modelError, setModelError] = useState(null);
  const modelRef = useRef(null);
  const timerRef = useRef(null);
  const historyRef = useRef([]); // last WINDOW checks, each a Set of class names
  const lastReportedRef = useRef('');

  useEffect(() => {
    if (!enabled) return;
    let mounted = true;
    (async () => {
      try {
        const model = await loadCocoSsdModel();
        if (!mounted) return;
        modelRef.current = model;
        setModelLoaded(true);
      } catch (err) {
        if (!mounted) return;
        setModelError('Failed to load object detection model');
        console.error('COCO-SSD load error:', err);
      }
    })();
    return () => { mounted = false; };
  }, [enabled]);

  useEffect(() => {
    if (!modelLoaded || !enabled) return;
    let active = true;

    const detect = async () => {
      if (!active) return;
      const video = videoRef?.current;
      if (modelRef.current && video && video.readyState >= 2 && video.videoWidth > 0) {
        try {
          const predictions = await modelRef.current.detect(video);
          const seen = new Set(
            predictions
              .filter(p => p.score >= MIN_SCORE && PROHIBITED_CLASSES.includes(p.class.toLowerCase()))
              .map(p => p.class)
          );
          const history = historyRef.current;
          history.push(seen);
          if (history.length > WINDOW) history.shift();

          const confirmed = PROHIBITED_CLASSES.filter(
            name => history.filter(s => s.has(name)).length >= REQUIRED_HITS
          );
          const key = confirmed.join('|');
          if (key !== lastReportedRef.current) {
            lastReportedRef.current = key;
            setProhibitedObjects(confirmed);
          }
        } catch (err) {
          console.error('Object detection error:', err);
        }
      }
      if (active) timerRef.current = setTimeout(detect, DETECT_INTERVAL_MS);
    };

    timerRef.current = setTimeout(detect, 0);
    return () => {
      active = false;
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [modelLoaded, videoRef, enabled]);

  const reset = useCallback(() => {
    setProhibitedObjects([]);
    historyRef.current = [];
    lastReportedRef.current = '';
  }, []);

  return { prohibitedObjects, modelLoaded, modelError, reset };
}
