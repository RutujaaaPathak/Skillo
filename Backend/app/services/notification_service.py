"""Notices to students about their exams.

A student has at most one notice per exam and kind. Sending the same kind
again (a second reschedule, the next marked answer) refreshes that notice and
makes it unread, instead of piling up copies. Callers commit.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.exam import Exam, ExamAssignment
from app.models.notification import Notification

ASSIGNED = "exam_assigned"
RESCHEDULED = "exam_rescheduled"
CANCELLED = "exam_cancelled"
REMINDER_DAY = "reminder_day"
REMINDER_SOON = "reminder_soon"
RESULTS = "results_published"
MARKED = "answers_marked"
REMINDERS = (REMINDER_DAY, REMINDER_SOON)

DAY_BEFORE = timedelta(hours=24)
SOON = timedelta(minutes=30)


def _naive(dt: datetime | None) -> datetime | None:
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _send(db: Session, exam: Exam, student_ids, kind: str, title: str, message: str,
          event_at: datetime | None = None) -> int:
    ids = set(student_ids)
    if not ids:
        return 0
    existing = {
        n.user_id: n for n in db.query(Notification).filter(
            Notification.exam_id == exam.id, Notification.kind == kind, Notification.user_id.in_(ids)).all()
    }
    values = {"title": title[:255], "message": message, "event_at": _naive(event_at),
              "is_read": False, "created_at": _now()}
    for uid in ids:
        note = existing.get(uid)
        if note:
            for field, value in values.items():
                setattr(note, field, value)
            continue
        try:
            with db.begin_nested():
                db.add(Notification(user_id=uid, exam_id=exam.id, kind=kind, category="exam", **values))
        except IntegrityError:
            pass  # another request sent the same notice a moment ago
    return len(ids)


def clear(db: Session, exam_id: int, kinds=None, student_id: int | None = None) -> None:
    """Take back notices that are no longer true."""
    q = db.query(Notification).filter(Notification.exam_id == exam_id)
    if kinds:
        q = q.filter(Notification.kind.in_(kinds))
    if student_id is not None:
        q = q.filter(Notification.user_id == student_id)
    q.delete(synchronize_session="fetch")


def _waiting(db: Session, exam: Exam) -> list[int]:
    """Students who have the exam but have not opened it."""
    return [sid for (sid,) in db.query(ExamAssignment.student_id).filter(
        ExamAssignment.exam_id == exam.id, ExamAssignment.status == "assigned").all()]


def _entry_rule(exam: Exam) -> str:
    if exam.allow_late_entry is False:
        return " Be ready before it starts: late entry is not allowed."
    if exam.late_entry_cutoff_minutes:
        return f" You can start up to {exam.late_entry_cutoff_minutes} minutes late."
    return ""


def exam_assigned(db: Session, exam: Exam, student_ids=None) -> None:
    ids = _waiting(db, exam) if student_ids is None else student_ids
    is_open = exam.status == "active"
    _send(db, exam, ids, ASSIGNED, f"{'Exam open now' if is_open else 'New exam'}: {exam.title}",
          f"{exam.subject}, {exam.duration_minutes} minutes, {exam.total_marks} marks.{'' if is_open else _entry_rule(exam)}",
          exam.start_time)


def exam_rescheduled(db: Session, exam: Exam, reason: str | None = None) -> None:
    ids = _waiting(db, exam)
    # Reminders for the old time are wrong now, and new ones are due again.
    clear(db, exam.id, REMINDERS)
    # The first notice shows the exam's time too: keep it right.
    db.query(Notification).filter(Notification.exam_id == exam.id, Notification.kind == ASSIGNED).update(
        {Notification.event_at: _naive(exam.start_time)}, synchronize_session="fetch")
    _send(db, exam, ids, RESCHEDULED, f"New time: {exam.title}",
          "Your teacher moved this exam." + (f" Reason: {reason}" if reason else ""), exam.start_time)


def exam_cancelled(db: Session, exam: Exam, reason: str | None = None) -> None:
    ids = [sid for (sid,) in db.query(ExamAssignment.student_id).filter(
        ExamAssignment.exam_id == exam.id, ExamAssignment.status.in_(["assigned", "started"])).all()]
    clear(db, exam.id, (ASSIGNED, RESCHEDULED, *REMINDERS))
    _send(db, exam, ids, CANCELLED, f"Cancelled: {exam.title}",
          "This exam will not take place." + (f" Reason: {reason}" if reason else ""))


def results_published(db: Session, exam: Exam, student_ids) -> None:
    _send(db, exam, student_ids, RESULTS, f"Result out: {exam.title}", "Your teacher published the results.")


def answers_marked(db: Session, exam: Exam, student_id: int, score: float | None, still_to_mark: int) -> None:
    if still_to_mark:
        message = f"{still_to_mark} more written answer{'' if still_to_mark == 1 else 's'} still to be marked."
    else:
        message = "All your written answers are marked." + (f" Your score is {score:g}%." if score is not None else "")
    _send(db, exam, [student_id], MARKED, f"Your teacher marked your answers: {exam.title}", message)


def send_exam_reminders(db: Session, now: datetime | None = None) -> int:
    """Remind students a day before and 30 minutes before an exam starts.
    Run by the scheduler; each reminder goes out once. Students who were told
    the time after that point (assigned or moved at short notice) are skipped."""
    now = now or _now()
    sent = 0
    exams = db.query(Exam).filter(
        Exam.status == "scheduled", Exam.start_time > now, Exam.start_time <= now + DAY_BEFORE).all()
    for exam in exams:
        start = _naive(exam.start_time)
        soon = start - now <= SOON
        kind, lead = (REMINDER_SOON, SOON) if soon else (REMINDER_DAY, DAY_BEFORE)
        told: dict[int, datetime] = {
            sid: _naive(at) for sid, at in db.query(ExamAssignment.student_id, ExamAssignment.assigned_at).filter(
                ExamAssignment.exam_id == exam.id, ExamAssignment.status == "assigned").all()
        }
        if not told:
            continue
        done = set()
        for n in db.query(Notification).filter(
                Notification.exam_id == exam.id, Notification.kind.in_([ASSIGNED, RESCHEDULED, kind])).all():
            if n.kind == kind:
                done.add(n.user_id)
            elif n.user_id in told:
                told[n.user_id] = max(told[n.user_id], _naive(n.created_at))
        ids = [sid for sid, at in told.items() if sid not in done and at <= start - lead]
        sent += _send(db, exam, ids, kind, f"{'Starting soon' if soon else 'Coming up'}: {exam.title}",
                      f"{exam.subject}, {exam.duration_minutes} minutes.{_entry_rule(exam)}", start)
    if sent:
        db.commit()
    return sent
