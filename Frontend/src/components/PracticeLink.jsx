import { Link } from 'react-router-dom';
import { practiceKey } from '../hooks/usePracticeTopics.js';

// Shown only for a topic that has practice questions right now.
export default function PracticeLink({ topics, subject, topic, className = 'text-secondary' }) {
  if (!topics.has(practiceKey(subject, topic))) return null;
  return (
    <Link
      to={`/student/practice?${new URLSearchParams({ subject: subject || '', topic: topic || '' })}`}
      aria-label={`Practise ${topic}`}
      className={`text-label-sm font-bold underline underline-offset-2 hover:opacity-80 shrink-0 ${className}`}
    >
      Practise
    </Link>
  );
}
