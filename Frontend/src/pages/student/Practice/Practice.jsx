import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import StudentLayout from '../../../components/StudentLayout.jsx';
import Icon from '../../../components/Icon.jsx';
import { practiceService } from '../../../services/practiceService.js';
import { practiceKey } from '../../../hooks/usePracticeTopics.js';
import PracticeQuiz from './PracticeQuiz.jsx';

const LENGTHS = [5, 10];
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const day = (d) => new Date(d).toLocaleDateString([], { day: 'numeric', month: 'short' });
const STATUS = {
  weak: { label: 'Weak', style: 'text-error' },
  average: { label: 'Average', style: 'text-secondary' },
  strong: { label: 'Strong', style: 'text-tertiary' },
};

function TopicRow({ item, chosen, busy, onStart }) {
  const status = STATUS[item.status];
  return (
    <li className={`p-md flex flex-wrap items-center gap-md ${chosen ? 'bg-surface-container-low' : ''}`}>
      <div className="flex-1 min-w-[200px]">
        <p className="font-bold text-primary">{item.topic}</p>
        <p className="text-sm text-on-surface-variant">{item.subject}, {plural(item.questions, 'question')}</p>
        <p className="text-sm mt-xs">
          {status
            ? <span className={`font-bold ${status.style}`}>{status.label}: {Math.round(item.exam_score)}% in exams</span>
            : <span className="text-on-surface-variant">Not in your exam results yet</span>}
          {item.last && <span className="text-on-surface-variant">. Last practice {day(item.last.at)}: {item.last.correct} of {item.last.total} right</span>}
        </p>
      </div>
      <button
        type="button" disabled={busy} onClick={() => onStart(item.subject, item.topic)}
        aria-label={`Practise ${item.topic}`}
        className="h-10 px-md rounded-lg bg-primary text-on-primary text-sm font-bold hover:opacity-90 disabled:opacity-50"
      >
        Practise
      </button>
    </li>
  );
}

function TopicList({ wanted, onStarted }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [count, setCount] = useState(LENGTHS[0]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    practiceService.topics()
      .then((d) => { if (alive) setData(d); })
      .catch((e) => { if (alive) setError(e.message || 'Could not load practice topics.'); });
    return () => { alive = false; };
  }, []);

  async function start(subject, topic) {
    setBusy(true);
    setError('');
    try {
      onStarted(await practiceService.start(subject, topic, count));
    } catch (e) {
      setError(e.message || 'Could not start the practice.');
      setBusy(false);
    }
  }

  const isWanted = (t) => Boolean(wanted) && practiceKey(t.subject, t.topic) === wanted.key;
  const topics = data ? [...data.topics].sort((a, b) => isWanted(b) - isWanted(a)) : [];

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-md mb-lg">
        <div>
          <h2 className="text-headline-md font-bold text-primary">Practice</h2>
          <p className="text-on-surface-variant max-w-[60ch]">Short quizzes with the answer after each question. No camera, no time limit, and nothing counts towards your marks.</p>
        </div>
        <fieldset className="flex items-center gap-xs">
          <legend className="sr-only">Questions in a quiz</legend>
          {LENGTHS.map((n) => (
            <label key={n} className={`relative px-md py-sm rounded-lg text-sm font-bold cursor-pointer border has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-secondary ${count === n ? 'bg-primary text-on-primary border-primary' : 'border-outline-variant text-on-surface-variant'}`}>
              <input type="radio" name="count" className="sr-only" checked={count === n} onChange={() => setCount(n)} />
              Up to {n} questions
            </label>
          ))}
        </fieldset>
      </div>

      {error && <p className="mb-md p-md rounded-lg bg-error-container text-error" role="alert">{error}</p>}
      {wanted && data && !topics.some(isWanted) && (
        <p className="mb-md p-md rounded-lg bg-surface-container-low text-on-surface-variant">There are no practice questions on {wanted.topic} right now.</p>
      )}

      {!data ? (!error && <p className="text-center py-xl text-on-surface-variant">Loading practice topics...</p>)
        : topics.length === 0 ? (
          <div className="text-center py-xl">
            <Icon name="school" className="text-on-surface-variant text-[48px] mb-md" />
            <h3 className="text-headline-sm text-primary font-bold mb-xs">No practice questions yet</h3>
            <p className="text-on-surface-variant">Topics show here when your teacher shares questions for practice.</p>
          </div>
        ) : (
          <ul className="bg-surface border border-outline-variant rounded-xl divide-y divide-outline-variant overflow-hidden">
            {topics.map((t) => <TopicRow key={practiceKey(t.subject, t.topic)} item={t} chosen={isWanted(t)} busy={busy} onStart={start} />)}
          </ul>
        )}

      {data?.weak_without_questions.length > 0 && (
        <p className="mt-md text-sm text-on-surface-variant">
          Also weak in your exams, but with no practice questions yet: {data.weak_without_questions.map((t) => `${t.topic} (${t.subject})`).join(', ')}.
        </p>
      )}
    </>
  );
}

export default function Practice() {
  const [params, setParams] = useSearchParams();
  const quizId = params.get('quiz');
  const topic = params.get('topic');
  const [started, setStarted] = useState(null); // the quiz just made, so it need not load again

  function open(quiz) {
    setStarted(quiz);
    setParams({ quiz: String(quiz.id) });
  }

  function leave() {
    setStarted(null);
    setParams({});
  }

  return (
    <StudentLayout title="Practice">
      <div className="p-gutter max-w-container-max mx-auto">
        {quizId ? (
          <PracticeQuiz
            key={quizId} quizId={quizId} initial={String(started?.id) === quizId ? started : null}
            onStarted={open} onLeave={leave}
          />
        ) : (
          <TopicList
            wanted={topic ? { topic, key: practiceKey(params.get('subject'), topic) } : null}
            onStarted={open}
          />
        )}
      </div>
    </StudentLayout>
  );
}
