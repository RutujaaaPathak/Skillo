import { useEffect, useState } from 'react';
import { practiceService } from '../services/practiceService.js';

export const practiceKey = (subject, topic) =>
  `${(subject || '').trim().toLowerCase()}|${(topic || '').trim().toLowerCase()}`;

const NONE = new Set();

// The topics this student can practise now, as a set of practiceKey().
export function usePracticeTopics() {
  const [topics, setTopics] = useState(NONE);
  useEffect(() => {
    let alive = true;
    practiceService.topics()
      .then((d) => { if (alive) setTopics(new Set(d.topics.map((t) => practiceKey(t.subject, t.topic)))); })
      .catch(() => { /* no links then */ });
    return () => { alive = false; };
  }, []);
  return topics;
}
