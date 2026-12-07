import { useState } from 'react';

const SCALES = [1, 1.2, 1.4, 1.7];
const KEY = 'exam_text_size';

function saved() {
  try {
    const i = Number(localStorage.getItem(KEY));
    return SCALES[i] ? i : 0;
  } catch { return 0; }
}

// The student's text size on the exam screen, remembered in this browser.
export function useTextSize() {
  const [level, setLevel] = useState(saved);
  const change = (next) => {
    setLevel(next);
    try { localStorage.setItem(KEY, String(next)); } catch { /* still works for now */ }
  };
  return {
    scale: SCALES[level],
    atSmallest: level === 0,
    atLargest: level === SCALES.length - 1,
    smaller: () => change(Math.max(0, level - 1)),
    larger: () => change(Math.min(SCALES.length - 1, level + 1)),
  };
}
