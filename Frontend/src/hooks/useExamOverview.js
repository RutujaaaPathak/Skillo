import { useEffect, useMemo, useRef, useState } from 'react';
import { examService } from '../services/examService.js';

const currentTime = () => Date.now();
const REFRESH_MS = 5 * 60 * 1000;

// Seconds until something changes for this exam (it opens, or time runs out).
const secondsLeft = (e) => (e.state === 'upcoming' ? e.opens_in_seconds : e.state === 'in_progress' ? e.time_left_seconds : null);

// The student's exams with live countdowns. Countdowns run from the seconds
// the server sent, so a wrong clock on the device does not matter. The list
// reloads by itself when an exam opens or a student's time runs out.
export function useExamOverview(refreshKey) {
  const [data, setData] = useState({ exams: null, at: 0 });
  const [error, setError] = useState('');
  const [now, setNow] = useState(currentTime);
  const [attempt, setAttempt] = useState(0);
  const lastTryRef = useRef(0);
  const busyRef = useRef(false);

  useEffect(() => {
    let cancelled = false;
    busyRef.current = true;
    lastTryRef.current = currentTime();
    examService.getMyExamOverview()
      .then(list => {
        if (cancelled) return;
        const at = currentTime();
        setData({ exams: Array.isArray(list) ? list : [], at });
        setNow(at);
        setError('');
      })
      .catch(err => {
        if (cancelled) return;
        // Keep showing what we have if a later reload fails.
        setData(d => (d.exams ? d : { exams: [], at: currentTime() }));
        setError(err?.message || 'Your exams could not be loaded.');
      })
      .finally(() => { if (!cancelled) busyRef.current = false; });
    return () => { cancelled = true; busyRef.current = false; };
  }, [refreshKey, attempt]);

  const exams = useMemo(() => {
    if (!data.exams) return null;
    const elapsed = Math.max(0, (now - data.at) / 1000);
    return data.exams.map(e => {
      const left = secondsLeft(e);
      return { ...e, secondsLeft: left == null ? null : Math.max(0, left - elapsed) };
    });
  }, [data, now]);

  useEffect(() => {
    if (!exams) return;
    const soonest = Math.min(Infinity, ...exams.filter(e => e.secondsLeft != null).map(e => e.secondsLeft));
    const id = setTimeout(() => {
      const t = currentTime();
      setNow(t);
      const sinceTry = t - lastTryRef.current;
      if (!busyRef.current && ((soonest <= 0 && sinceTry > 2000) || sinceTry > REFRESH_MS)) setAttempt(a => a + 1);
    }, soonest < 660 ? 1000 : 15000);
    return () => clearTimeout(id);
  }, [exams]);

  return { exams, error };
}
