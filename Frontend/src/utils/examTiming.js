// How exam times are worded for students, in one place so every page says
// the same thing.

// Students can do the security check this long before the exam opens.
export const CHECK_IN_MINUTES = 30;

const at = (d) => new Date(d).getTime();
export const clockTime = (d) => new Date(d).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
export const dayTime = (d) => new Date(d).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const sameDay = (a, b) => new Date(a).toDateString() === new Date(b).toDateString();

// "2 days", "3 h 20 min", "12 min", and "4:32" for the last ten minutes.
export function countdown(seconds) {
  const s = Math.max(0, Math.ceil(seconds));
  if (s < 600) return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  const mins = Math.ceil(s / 60);
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h} h${mins % 60 ? ` ${mins % 60} min` : ''}`;
  const d = Math.round(h / 24);
  return `${d} day${d === 1 ? '' : 's'}`;
}

// The three times that matter, plus anything the student could trip over.
export function examTimes(exam) {
  const start = at(exam.start_time);
  const closes = at(exam.closes_at);
  const startBy = exam.start_by ? at(exam.start_by) : null;
  const noLateEntry = startBy === start;
  const lastStart = startBy ?? closes;
  const short = (ms) => (sameDay(ms, start) ? clockTime(ms) : dayTime(ms));
  const fullTimeUntil = closes - exam.duration_minutes * 60000;

  let note = null;
  if (noLateEntry) {
    note = `Finish the security check before ${clockTime(start)}. Late entry is not allowed.`;
  } else if (fullTimeUntil >= start && fullTimeUntil < lastStart) {
    note = fullTimeUntil === start
      ? `Start on time to get the full ${exam.duration_minutes} min.`
      : `Start by ${short(fullTimeUntil)} to get the full ${exam.duration_minutes} min.`;
  }
  return { opens: dayTime(start), latestStart: short(Math.min(lastStart, closes)), closes: short(closes), noLateEntry, note };
}

// Remember which exam the instructions, security check and exam pages are for.
export function chooseExam(examId) {
  localStorage.setItem('active_exam_id', examId);
  localStorage.removeItem('session_token');
  localStorage.removeItem('offline_package');
}

const NEED_LABELS = { camera: 'camera', microphone: 'microphone', voice: 'voice check', fullscreen: 'fullscreen' };
export function needsText(needs = []) {
  const names = needs.map(n => NEED_LABELS[n]).filter(Boolean);
  if (names.length < 2) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}
