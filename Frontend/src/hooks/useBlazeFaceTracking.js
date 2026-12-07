import { useRef, useCallback, useEffect, useState } from 'react';

// Face tracking runs a few times a second, not on every animation frame:
// that is plenty for multi-second rules and keeps low-end laptops usable.
const TRACK_INTERVAL_MS = 200;

export function useBlazeFaceTracking({ videoRef, enabled = true, onFaces }) {
  const [model, setModel] = useState(null);
  const [isModelLoading, setIsModelLoading] = useState(false);
  const [error, setError] = useState(null);

  const timerRef = useRef(null);
  const isTrackingRef = useRef(false);
  // Always call the latest callback. Keeping the first one meant it read
  // stale state (session token, settings) for the whole exam.
  const onFacesRef = useRef(onFaces);
  useEffect(() => { onFacesRef.current = onFaces; });

  // Initialize BlazeFace model
  useEffect(() => {
    let cancelled = false;

    const loadModel = async () => {
      setIsModelLoading(true);
      try {
        // Loaded here, as in the other hooks. An import at the top of this file
        // made the built exam page crash (the dev server was fine).
        const tf = await import('@tensorflow/tfjs');
        const blazeface = await import('@tensorflow-models/blazeface');
        await tf.ready();
        const loadedModel = await blazeface.load();
        if (!cancelled) {
          setModel(loadedModel);
          setError(null);
        }
      } catch (err) {
        if (!cancelled) {
          setError(`Failed to load face detection model: ${err.message}`);
          console.error('BlazeFace load error:', err);
        }
      } finally {
        if (!cancelled) {
          setIsModelLoading(false);
        }
      }
    };

    loadModel();
    return () => { cancelled = true; };
  }, []);

  const stopTracking = useCallback(() => {
    isTrackingRef.current = false;
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const startTracking = useCallback(() => {
    if (!model || isTrackingRef.current) return;
    isTrackingRef.current = true;

    const track = async () => {
      if (!isTrackingRef.current) return;
      const video = videoRef.current;
      if (video && video.readyState >= 2 && video.videoWidth > 0) {
        try {
          const predictions = await model.estimateFaces(video, false);
          // Pass the real frame size: coordinates are in video pixels.
          onFacesRef.current?.(predictions, video.videoWidth, video.videoHeight);
        } catch (err) {
          console.error('BlazeFace prediction error:', err);
        }
      }
      if (isTrackingRef.current) {
        timerRef.current = setTimeout(track, TRACK_INTERVAL_MS);
      }
    };

    timerRef.current = setTimeout(track, 0);
  }, [model, videoRef]);

  // Start when the model is ready and tracking is enabled; stop otherwise.
  useEffect(() => {
    if (enabled && model) {
      startTracking();
    } else {
      stopTracking();
    }
    return () => stopTracking();
  }, [enabled, model, startTracking, stopTracking]);

  return {
    model,
    isModelLoading,
    error,
    startTracking,
    stopTracking,
  };
}

// Helper to convert BlazeFace predictions to the format expected by existing code
// BlazeFace returns: [{ topLeft: [x, y], bottomRight: [x, y], landmarks: [[x,y],...], probability: [score] }]
export function convertBlazeFaceToTrackingFormat(predictions, videoWidth, videoHeight) {
  if (!predictions || predictions.length === 0) return [];
  const vw = videoWidth || 1;
  const vh = videoHeight || 1;

  return predictions
    .filter(pred => (pred.probability?.[0] || 0) >= 0.35)
    .map(pred => {
    const [x1, y1] = pred.topLeft;
    const [x2, y2] = pred.bottomRight;

    return {
      x: x1,
      y: y1,
      width: x2 - x1,
      height: y2 - y1,
      // Normalized center for gaze tracking
      cx: (x1 + x2) / 2 / vw,
      cy: (y1 + y2) / 2 / vh,
      // Landmarks: [rightEye, leftEye, nose, mouth, rightEar, leftEar]
      landmarks: pred.landmarks || [],
      confidence: pred.probability?.[0] || 1.0,
    };
  });
}
