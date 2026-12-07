"""Live room controls while an exam is running.

The teacher sees who hasn't started, who is writing (time left, answers
saved, alerts) and who has submitted; gives extra time to everyone or one
student; sends a message to everyone or one student; ends the exam early;
and marks an alert as a false alarm so it no longer counts against the
student. The student's exam screen asks every few seconds for its time left
and any messages, and can send the teacher a question, which the teacher
answers for that student or for everyone."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_teacher_or_admin
from app.database import get_db
from app.models.exam import Exam, ExamAssignment, ExamQuestion, ExamSession, StudentAnswer
from app.models.exam_message import ExamMessage
from app.models.proctor_event import ProctorEvent
from app.models.risk_report import ProctorRiskReport
from app.models.user import User
from app.services.exam_service import SYNC_ALLOWANCE, ExamService
from app.services.risk_service import ProctorRiskService

router = APIRouter(prefix="/teacher/live", tags=["Live room"])
student_router = APIRouter(prefix="/students/exams", tags=["Live room"])

OPEN = ("downloaded", "started")
MAX_EXTRA = 180       # minutes one request can add
MAX_WAITING = 3       # questions one student can have waiting for an answer
RECENT = timedelta(hours=12)  # ended exams stay in the live room this long


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


# ── Schemas ──

class LiveExam(BaseModel):
    id: int
    title: str
    subject: str
    status: str
    start_time: datetime
    closes_at: datetime
    ended_at: datetime | None = None
    duration_minutes: int
    extra_minutes: int
    assigned: int
    writing: int
    submitted: int
    not_started: int


class LiveStudent(BaseModel):
    student_id: int
    name: str
    email: str
    state: str  # not_started | writing | submitted | absent
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    time_left_seconds: int | None = None
    extra_minutes: int
    answered: int
    total_questions: int
    last_saved_at: datetime | None = None
    risk_score: float | None = None
    risk_level: str | None = None
    open_alerts: int  # high or critical alerts not marked as false alarms


class LiveMessage(BaseModel):
    id: int
    text: str
    student_id: int | None = None
    student_name: str | None = None
    reply_to_id: int | None = None
    created_at: datetime


class LiveReply(BaseModel):
    text: str
    to_everyone: bool
    created_at: datetime


class LiveQuestion(BaseModel):
    """A question a student asked during the exam."""
    id: int
    text: str
    student_id: int
    student_name: str | None = None
    question_id: int | None = None
    question_number: int | None = None  # on the teacher's paper
    question_text: str | None = None
    created_at: datetime
    handled_at: datetime | None = None
    replies: list[LiveReply] = []


class LiveRoom(BaseModel):
    exam: LiveExam
    students: list[LiveStudent]
    messages: list[LiveMessage]
    questions: list[LiveQuestion]
    server_time: datetime


class ExtendIn(BaseModel):
    minutes: int = Field(..., ge=1, le=MAX_EXTRA)
    student_id: int | None = None


class TextIn(BaseModel):
    text: str = Field(..., max_length=500)

    @field_validator("text")
    @classmethod
    def not_blank(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("Write a message first")
        return v


class MessageIn(TextIn):
    student_id: int | None = None
    reply_to_id: int | None = None  # the student question this answers


class AskIn(TextIn):
    session_token: str
    question_id: int | None = None


class DismissIn(BaseModel):
    dismissed: bool = True


class StudentLive(BaseModel):
    state: str  # open | closed
    time_remaining_seconds: int
    extra_minutes: int
    ended_by_teacher: bool
    messages: list[LiveMessage]
    questions: list[LiveQuestion]  # the ones this student asked


# ── Helpers ──

def _own_exam(db: Session, exam_id: int, user: User) -> Exam:
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    if user.role != "admin" and exam.teacher_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only manage your own exams")
    ExamService._refresh_exam_status(db, exam)  # the scheduler runs every 30 s; be exact here
    return exam


def _latest_sessions(db: Session, exam_id: int) -> dict[int, ExamSession]:
    """The newest attempt per assignment."""
    out: dict[int, ExamSession] = {}
    for s in (db.query(ExamSession).filter(ExamSession.exam_id == exam_id)
              .order_by(ExamSession.downloaded_at, ExamSession.id).all()):
        out[s.assignment_id] = s
    return out


def _state(a: ExamAssignment, s: ExamSession | None) -> str:
    if s is not None and s.status in OPEN:
        return "writing"
    if (s is not None and s.status == "submitted") or a.status in ("submitted", "reviewed"):
        return "submitted"
    if a.status == "absent":
        return "absent"
    return "not_started"


def _counts(db: Session, exam: Exam) -> dict[str, int]:
    sessions = _latest_sessions(db, exam.id)
    states = [_state(a, sessions.get(a.id)) for a in exam.assignments]
    return {
        "assigned": len(states),
        "writing": states.count("writing"),
        "submitted": states.count("submitted"),
        "not_started": states.count("not_started"),
    }


def _live_exam(db: Session, exam: Exam) -> LiveExam:
    return LiveExam(
        id=exam.id, title=exam.title, subject=exam.subject, status=exam.status,
        start_time=exam.start_time, closes_at=ExamService.window_end(exam), ended_at=exam.ended_at,
        duration_minutes=exam.duration_minutes, extra_minutes=exam.extra_minutes or 0, **_counts(db, exam),
    )


def _messages(db: Session, exam_id: int, student_id: int | None = None) -> list[LiveMessage]:
    q = db.query(ExamMessage).filter(ExamMessage.exam_id == exam_id, ExamMessage.from_student.is_(False))
    if student_id is not None:
        q = q.filter((ExamMessage.student_id.is_(None)) | (ExamMessage.student_id == student_id))
    rows = q.order_by(ExamMessage.created_at, ExamMessage.id).all()
    names = {u.id: u.name for u in db.query(User).filter(User.id.in_({m.student_id for m in rows if m.student_id})).all()}
    return [LiveMessage(id=m.id, text=m.text, student_id=m.student_id, student_name=names.get(m.student_id),
                        reply_to_id=m.reply_to_id, created_at=m.created_at) for m in rows]


def _questions(db: Session, exam_id: int, student_id: int | None = None) -> list[LiveQuestion]:
    """Questions students asked, oldest first, with the teacher's answers."""
    q = db.query(ExamMessage).filter(ExamMessage.exam_id == exam_id, ExamMessage.from_student.is_(True))
    if student_id is not None:
        q = q.filter(ExamMessage.student_id == student_id)
    asked = q.order_by(ExamMessage.created_at, ExamMessage.id).all()
    if not asked:
        return []
    replies: dict[int, list[LiveReply]] = {}
    for m in (db.query(ExamMessage).filter(ExamMessage.reply_to_id.in_([a.id for a in asked]))
              .order_by(ExamMessage.created_at, ExamMessage.id).all()):
        replies.setdefault(m.reply_to_id, []).append(
            LiveReply(text=m.text, to_everyone=m.student_id is None, created_at=m.created_at))
    names = {u.id: u.name for u in db.query(User).filter(User.id.in_({a.student_id for a in asked})).all()}
    paper = {}
    if any(a.question_id for a in asked):
        links = db.query(ExamQuestion).filter(ExamQuestion.exam_id == exam_id).order_by(ExamQuestion.order_index, ExamQuestion.id).all()
        paper = {l.question_id: (n, l.question.question_text) for n, l in enumerate(links, 1)}
    out = []
    for a in asked:
        number, question_text = paper.get(a.question_id, (None, None))
        out.append(LiveQuestion(
            id=a.id, text=a.text, student_id=a.student_id, student_name=names.get(a.student_id),
            question_id=a.question_id, question_number=number, question_text=question_text,
            created_at=a.created_at, handled_at=a.handled_at, replies=replies.get(a.id, []),
        ))
    return out


def _asked(db: Session, exam_id: int, message_id: int) -> ExamMessage:
    m = db.query(ExamMessage).filter(ExamMessage.id == message_id, ExamMessage.exam_id == exam_id,
                                     ExamMessage.from_student.is_(True)).first()
    if not m:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    return m


def _own_session(db: Session, exam_id: int, token: str, user: User) -> ExamSession:
    s = db.query(ExamSession).filter(ExamSession.session_token == token).first()
    if not s or s.exam_id != exam_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if s.student_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Session does not belong to this student")
    return s


def _room(db: Session, exam: Exam) -> LiveRoom:
    now = _now()
    sessions = _latest_sessions(db, exam.id)
    session_ids = [s.id for s in sessions.values()]
    total_questions = db.query(func.count(ExamQuestion.id)).filter(ExamQuestion.exam_id == exam.id).scalar() or 0

    answered, last_saved = {}, {}
    if session_ids:
        rows = (db.query(StudentAnswer.exam_session_id, func.count(StudentAnswer.id), func.max(StudentAnswer.synced_at))
                .filter(StudentAnswer.exam_session_id.in_(session_ids),
                        func.coalesce(func.trim(StudentAnswer.answer_text), "") != "")
                .group_by(StudentAnswer.exam_session_id).all())
        answered = {sid: n for sid, n, _ in rows}
        last_saved = {sid: last for sid, _, last in rows}
    risk = {r.exam_session_id: r for r in db.query(ProctorRiskReport)
            .filter(ProctorRiskReport.exam_session_id.in_(session_ids or [-1])).all()}
    alerts = dict(db.query(ProctorEvent.exam_session_id, func.count(ProctorEvent.id))
                  .filter(ProctorEvent.exam_session_id.in_(session_ids or [-1]),
                          ProctorEvent.severity.in_(["high", "critical"]),
                          ProctorEvent.dismissed_at.is_(None))
                  .group_by(ProctorEvent.exam_session_id).all())

    order = {"writing": 0, "not_started": 1, "submitted": 2, "absent": 3}
    students = []
    for a in exam.assignments:
        s = sessions.get(a.id)
        state = _state(a, s)
        left = None
        if state == "writing":
            left = max(0, int((ExamService.session_deadline(s, exam) - now).total_seconds()))
        r = risk.get(s.id) if s else None
        students.append(LiveStudent(
            student_id=a.student_id, name=a.student.name if a.student else f"Student #{a.student_id}",
            email=a.student.email if a.student else "", state=state,
            started_at=s.downloaded_at if s else None, submitted_at=s.submitted_at if s else a.submitted_at,
            time_left_seconds=left, extra_minutes=a.extra_minutes or 0,
            answered=answered.get(s.id, 0) if s else 0, total_questions=total_questions,
            last_saved_at=last_saved.get(s.id) if s else None,
            risk_score=r.risk_score if r else None, risk_level=r.risk_level if r else None,
            open_alerts=alerts.get(s.id, 0) if s else 0,
        ))
    students.sort(key=lambda x: (order.get(x.state, 9), -x.open_alerts, x.name.lower()))
    return LiveRoom(exam=_live_exam(db, exam), students=students, messages=_messages(db, exam.id),
                    questions=_questions(db, exam.id), server_time=now)


def _assignment(exam: Exam, student_id: int) -> ExamAssignment:
    a = next((a for a in exam.assignments if a.student_id == student_id), None)
    if not a:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This student is not assigned to the exam")
    return a


def _require_running(exam: Exam) -> None:
    if exam.ended_at or exam.status != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This exam is not running.")


# ── Teacher ──

@router.get("/exams", response_model=list[LiveExam])
def live_exams(db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """Exams running now, coming up, or that closed in the last 12 hours."""
    q = db.query(Exam).filter(Exam.status.in_(["active", "scheduled", "completed"]))
    if user.role != "admin":
        q = q.filter(Exam.teacher_id == user.id)
    now = _now()
    exams = [e for e in q.all() if e.status != "completed" or ExamService.window_end(e) >= now - RECENT]
    rank = {"active": 0, "scheduled": 1, "completed": 2}
    exams.sort(key=lambda e: (rank[e.status], _naive(e.start_time) if e.status != "completed" else now - _naive(ExamService.window_end(e))))
    return [_live_exam(db, e) for e in exams]


@router.get("/exams/{exam_id}", response_model=LiveRoom)
def live_room(exam_id: int, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    return _room(db, _own_exam(db, exam_id, user))


@router.post("/exams/{exam_id}/extend", response_model=LiveRoom)
def extend(exam_id: int, data: ExtendIn, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    exam = _own_exam(db, exam_id, user)
    if exam.ended_at or exam.status == "cancelled":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This exam has ended.")
    if data.student_id is None:
        _require_running(exam)
        exam.extra_minutes = (exam.extra_minutes or 0) + data.minutes
        who = "everyone"
    else:
        a = _assignment(exam, data.student_id)
        s = _latest_sessions(db, exam.id).get(a.id)
        state = _state(a, s)
        if state in ("submitted", "absent"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="This student has already finished the exam.")
        if exam.status == "completed" and state != "writing":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This exam has closed.")
        if state == "writing" and ExamService.session_deadline(s, exam) + SYNC_ALLOWANCE <= _now():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="This student's time is already over and the paper is being submitted.")
        a.extra_minutes = (a.extra_minutes or 0) + data.minutes
        who = f"student {data.student_id}"
    ExamService._log_audit(db, user.id, "exam_time_extended", f"exam {exam.id}: +{data.minutes} min for {who}")
    db.commit()
    db.refresh(exam)
    return _room(db, exam)


@router.post("/exams/{exam_id}/messages", response_model=LiveMessage, status_code=status.HTTP_201_CREATED)
def send_message(exam_id: int, data: MessageIn, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    exam = _own_exam(db, exam_id, user)
    if exam.ended_at or exam.status in ("completed", "cancelled", "draft"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Messages can be sent while the exam is scheduled or running.")
    if data.student_id is not None:
        _assignment(exam, data.student_id)
    if data.reply_to_id is not None:
        asked = _asked(db, exam.id, data.reply_to_id)
        if data.student_id not in (None, asked.student_id):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Answer the student who asked, or everyone.")
        asked.handled_at = asked.handled_at or _now()
    m = ExamMessage(exam_id=exam.id, sender_id=user.id, student_id=data.student_id, text=data.text,
                    reply_to_id=data.reply_to_id)
    db.add(m)
    db.commit()
    db.refresh(m)
    name = db.query(User.name).filter(User.id == m.student_id).scalar() if m.student_id else None
    return LiveMessage(id=m.id, text=m.text, student_id=m.student_id, student_name=name,
                       reply_to_id=m.reply_to_id, created_at=m.created_at)


@router.post("/exams/{exam_id}/questions/{message_id}/seen", response_model=LiveRoom)
def mark_question_seen(exam_id: int, message_id: int, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """No written answer needed. The student sees that the teacher read it."""
    exam = _own_exam(db, exam_id, user)
    asked = _asked(db, exam.id, message_id)
    asked.handled_at = asked.handled_at or _now()
    db.commit()
    return _room(db, exam)


@router.post("/exams/{exam_id}/end", response_model=LiveRoom)
def end_exam(exam_id: int, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """Everyone's time is up now. Open papers keep the usual two minutes for
    their last answers to arrive, then they are submitted and graded."""
    exam = _own_exam(db, exam_id, user)
    _require_running(exam)
    exam.ended_at = _now()
    exam.status = "completed"
    ExamService._log_audit(db, user.id, "exam_ended_early", f"exam {exam.id}")
    db.commit()
    db.refresh(exam)
    return _room(db, exam)


@router.post("/events/{event_id}/dismiss")
def dismiss_event(event_id: int, data: DismissIn, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """Mark an alert as a false alarm (or undo that). The student's risk
    score is worked out again without it."""
    event = db.query(ProctorEvent).filter(ProctorEvent.id == event_id).first()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    _own_exam(db, event.exam_id, user)
    event.dismissed_at = _now() if data.dismissed else None
    event.dismissed_by = user.id if data.dismissed else None
    db.commit()
    report = ProctorRiskService.update_risk_report(db, event.exam_session_id)
    return {"id": event.id, "dismissed_at": event.dismissed_at,
            "risk_score": report.risk_score, "risk_level": report.risk_level}


# ── Student ──

def _student_questions(db: Session, exam_id: int, student_id: int) -> list[LiveQuestion]:
    # The paper may be shuffled, so the teacher's numbering means nothing here.
    return [q.model_copy(update={"question_number": None, "question_text": None}) for q in _questions(db, exam_id, student_id)]


def _student_messages(db: Session, exam_id: int, student_id: int) -> list[LiveMessage]:
    """Notes for this student. An answer sent to everyone is a plain note for
    the students who did not ask."""
    own = {i for (i,) in db.query(ExamMessage.id).filter(
        ExamMessage.exam_id == exam_id, ExamMessage.student_id == student_id, ExamMessage.from_student.is_(True)).all()}
    return [m if m.reply_to_id in own else m.model_copy(update={"reply_to_id": None})
            for m in _messages(db, exam_id, student_id)]


@student_router.get("/{exam_id}/live", response_model=StudentLive)
def student_live(exam_id: int, session_token: str = Query(...), db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """Time left and messages, for the exam screen to check every few seconds."""
    s = _own_session(db, exam_id, session_token, user)
    exam = s.exam
    deadline = ExamService.session_deadline(s, exam)
    left = max(0, int((deadline - _now()).total_seconds()))
    return StudentLive(
        state="open" if s.status in OPEN and left > 0 else "closed",
        time_remaining_seconds=left if s.status in OPEN else 0,
        extra_minutes=(exam.extra_minutes or 0) + ((s.assignment.extra_minutes or 0) if s.assignment else 0),
        ended_by_teacher=bool(exam.ended_at),
        messages=_student_messages(db, exam.id, user.id),
        questions=_student_questions(db, exam.id, user.id),
    )


@student_router.post("/{exam_id}/ask", response_model=list[LiveQuestion], status_code=status.HTTP_201_CREATED)
def ask_teacher(exam_id: int, data: AskIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Send the teacher a question while writing. Returns all of this
    student's questions in the exam."""
    s = _own_session(db, exam_id, data.session_token, user)
    if s.status not in OPEN or ExamService.session_deadline(s, s.exam) <= _now():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Your exam is over, so questions can no longer be sent.")
    if data.question_id is not None and not db.query(ExamQuestion.id).filter(
            ExamQuestion.exam_id == exam_id, ExamQuestion.question_id == data.question_id).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That question is not in this exam.")
    waiting = db.query(func.count(ExamMessage.id)).filter(
        ExamMessage.exam_id == exam_id, ExamMessage.student_id == user.id,
        ExamMessage.from_student.is_(True), ExamMessage.handled_at.is_(None)).scalar()
    if waiting >= MAX_WAITING:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"You have {waiting} questions waiting. Wait for your teacher to answer one first.")
    db.add(ExamMessage(exam_id=exam_id, sender_id=user.id, student_id=user.id, text=data.text,
                       from_student=True, question_id=data.question_id))
    db.commit()
    return _student_questions(db, exam_id, user.id)
