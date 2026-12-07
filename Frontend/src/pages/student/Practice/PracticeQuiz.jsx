import { useEffect, useRef, useState } from 'react';
import Icon from '../../../components/Icon.jsx';
import { practiceService } from '../../../services/practiceService.js';

const isOpen = (item) => !item.answered || item.correct === null;
const primary = 'h-10 px-md rounded-lg bg-primary text-on-primary text-sm font-bold hover:opacity-90 disabled:opacity-50';
const secondary = 'h-10 px-md rounded-lg border border-outline text-primary text-sm font-bold hover:bg-surface-container-low disabled:opacity-50';

function Options({ item, value, onChange }) {
  return (
    <fieldset className="space-y-sm" disabled={item.answered}>
      <legend className="sr-only">Choose an answer</legend>
      {item.options.map((option, i) => {
        const right = item.answered && option === item.correct_answer;
        const wrong = item.answered && !right && option === item.your_answer;
        const picked = !item.answered && option === value;
        return (
          <label key={i} className={`flex items-center gap-sm p-md rounded-lg border has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-secondary ${item.answered ? '' : 'cursor-pointer hover:bg-surface-container-low'} ${
            right ? 'border-tertiary border-2' : wrong ? 'border-error border-2' : picked ? 'border-primary bg-surface-container-low' : 'border-outline-variant'}`}>
            <input type="radio" name={`q${item.question_id}`} className="accent-primary" checked={(item.answered ? item.your_answer : value) === option} onChange={() => onChange(option)} />
            <span className="flex-1 min-w-0 break-words">{option}</span>
            {right && <span className="text-sm font-bold text-tertiary">Right answer</span>}
            {wrong && <span className="text-sm font-bold text-error">Your answer</span>}
          </label>
        );
      })}
    </fieldset>
  );
}

function Feedback({ item, busy, onSelfMark }) {
  const written = item.question_type !== 'mcq';
  return (
    <div className="mt-md p-md rounded-lg bg-surface-container-low" role="status">
      {item.correct === null
        ? <p className="font-bold text-primary">Compare your answer with the model answer</p>
        : <p className={`font-bold flex items-center gap-xs ${item.correct ? 'text-tertiary' : 'text-error'}`}><Icon name={item.correct ? 'check_circle' : 'cancel'} />{item.correct ? 'Right' : 'Not right yet'}</p>}
      {written && <p className="mt-sm whitespace-pre-wrap break-words"><span className="font-bold">Model answer: </span>{item.correct_answer || 'Your teacher did not add one.'}</p>}
      {item.explanation && <p className="mt-sm whitespace-pre-wrap break-words text-on-surface-variant">{item.explanation}</p>}
      {item.correct === null && (
        <div className="mt-md flex flex-wrap gap-sm">
          <button type="button" className={primary} disabled={busy} onClick={() => onSelfMark(true)}>I got it</button>
          <button type="button" className={secondary} disabled={busy} onClick={() => onSelfMark(false)}>Not yet</button>
        </div>
      )}
    </div>
  );
}

function Summary({ quiz, busy, onAgain, onLeave }) {
  const right = quiz.items.filter((i) => i.correct).length;
  const missed = quiz.items.filter((i) => !i.correct);
  return (
    <div>
      <h2 className="text-headline-md font-bold text-primary">{right} of {quiz.items.length} right</h2>
      <p className="text-on-surface-variant mb-lg">{quiz.topic}, {quiz.subject}. This does not count towards your marks.</p>
      {missed.length > 0 && (
        <section className="mb-lg">
          <h3 className="font-bold text-primary mb-sm">Look at these again</h3>
          <ul className="bg-surface border border-outline-variant rounded-xl divide-y divide-outline-variant">
            {missed.map((i) => (
              <li key={i.question_id} className="p-md">
                <p className="whitespace-pre-wrap break-words">{i.question_text}</p>
                {i.correct_answer && <p className="text-sm text-on-surface-variant mt-xs whitespace-pre-wrap break-words">Answer: {i.correct_answer}</p>}
              </li>
            ))}
          </ul>
        </section>
      )}
      <div className="flex flex-wrap gap-sm">
        <button type="button" className={primary} disabled={busy} onClick={onAgain}>Practise this topic again</button>
        <button type="button" className={secondary} onClick={onLeave}>Choose another topic</button>
      </div>
    </div>
  );
}

export default function PracticeQuiz({ quizId, initial, onStarted, onLeave }) {
  const [quiz, setQuiz] = useState(initial);
  // The question on screen; null means the first one still to do.
  const [currentId, setCurrentId] = useState(null);
  const [value, setValue] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const heading = useRef(null);

  useEffect(() => {
    if (initial) return undefined;
    let alive = true;
    practiceService.get(quizId)
      .then((q) => { if (alive) setQuiz(q); })
      .catch((e) => { if (alive) setError(e.message || 'Could not load this practice.'); });
    return () => { alive = false; };
  }, [quizId, initial]);

  const item = quiz && (quiz.items.find((i) => i.question_id === currentId) || quiz.items.find(isOpen));
  const shownId = item?.question_id;
  useEffect(() => { heading.current?.focus(); }, [shownId]);

  async function run(call, then) {
    setBusy(true);
    setError('');
    try {
      then(await call());
    } catch (e) {
      setError(e.message || 'That did not work. Try again.');
      // The question may have been withdrawn: show what is left.
      practiceService.get(quizId).then((q) => {
        if (!q.items.some((i) => i.question_id === shownId)) setValue('');
        setQuiz(q);
      }).catch(() => {});
    } finally {
      setBusy(false);
    }
  }

  const stay = (q) => { setCurrentId(shownId); setQuiz(q); };

  function check(e) {
    e.preventDefault();
    if (item.answered || busy || !value.trim()) return;
    run(() => practiceService.answer(quizId, shownId, value), stay);
  }

  function next() {
    setCurrentId(null);
    setValue('');
    setError('');
  }

  const alertBox = error && <p className="mb-md p-md rounded-lg bg-error-container text-error" role="alert">{error}</p>;
  if (!quiz || quiz.items.length === 0) {
    return (
      <>
        {alertBox}
        {!error && <p className="py-xl text-center text-on-surface-variant">{quiz ? 'These questions are no longer available for practice.' : 'Loading your practice...'}</p>}
        {(error || quiz) && <button type="button" className={secondary} onClick={onLeave}>Back to topics</button>}
      </>
    );
  }
  if (!item) {
    return (
      <>
        {alertBox}
        <Summary
          quiz={quiz} busy={busy} onLeave={onLeave}
          onAgain={() => run(() => practiceService.start(quiz.subject, quiz.topic, quiz.items.length > 5 ? 10 : 5), onStarted)}
        />
      </>
    );
  }

  const number = quiz.items.indexOf(item) + 1;
  const last = !quiz.items.some((i) => i !== item && isOpen(i));
  return (
    <div className="max-w-3xl">
      <div className="flex items-center justify-between gap-md mb-md">
        <p className="text-sm text-on-surface-variant">{quiz.topic}, {quiz.subject}</p>
        <button type="button" onClick={onLeave} className="text-sm font-bold text-secondary hover:underline">Stop practising</button>
      </div>
      {alertBox}
      <form onSubmit={check} className="bg-surface border border-outline-variant rounded-xl p-md md:p-lg">
        <h2 ref={heading} tabIndex={-1} className="text-sm font-bold text-on-surface-variant mb-sm outline-none!">Question {number} of {quiz.items.length}</h2>
        <p className="text-lg text-primary mb-md whitespace-pre-wrap break-words">{item.question_text}</p>
        {item.options ? <Options item={item} value={value} onChange={setValue} /> : item.answered ? (
          <p className="p-md rounded-lg border border-outline-variant whitespace-pre-wrap break-words"><span className="font-bold">Your answer: </span>{item.your_answer}</p>
        ) : (
          <textarea
            aria-label="Your answer" rows={item.question_type === 'long_answer' ? 8 : 3} maxLength={5000} value={value} onChange={(e) => setValue(e.target.value)}
            className="w-full p-md rounded-lg border border-outline bg-surface-container-lowest focus-visible:outline-2 focus-visible:outline-secondary"
          />
        )}
        {item.answered && (
          <Feedback item={item} busy={busy} onSelfMark={(correct) => run(() => practiceService.selfMark(quizId, shownId, correct), stay)} />
        )}
        <div className="mt-md">
          {!item.answered
            ? <button key="check" type="submit" className={primary} disabled={busy || !value.trim()}>Check answer</button>
            : item.correct !== null && <button key="next" type="button" className={primary} onClick={next}>{last ? 'See how you did' : 'Next question'}</button>}
        </div>
      </form>
    </div>
  );
}
