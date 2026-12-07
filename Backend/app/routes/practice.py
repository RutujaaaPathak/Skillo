"""Practice quizzes on one topic, from questions teachers have shared.

Practice shows the right answer, so a question is used only when its teacher
shared it, and never while it is in an exam that has not finished. Students
see questions from teachers who have given them an exam. Nothing here counts
towards marks, and it is closed to a student who is writing an exam."""
import json
import random
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.dependencies import require_student, require_teacher_or_admin
from app.database import get_db
from app.models.exam import Exam, ExamAssignment, ExamQuestion, ExamSession
from app.models.practice import PracticeQuiz
from app.models.question import Question
from app.models.user import User
from app.services.exam_service import ExamService
from app.services.grading import grade_mcq, grade_written

router = APIRouter(prefix="/students/practice", tags=["Practice"])
teacher_router = APIRouter(prefix="/teacher/practice", tags=["Practice"])

OPEN = ("downloaded", "started")


# ── Schemas ──

class LastPractice(BaseModel):
    correct: int
    total: int
    at: datetime


class PracticeTopic(BaseModel):
    subject: str
    topic: str
    questions: int
    exam_score: float | None = None  # share of this topic right in exams
    status: str | None = None        # weak | average | strong
    last: LastPractice | None = None


class MissingTopic(BaseModel):
    subject: str
    topic: str


class PracticeTopics(BaseModel):
    topics: list[PracticeTopic]
    weak_without_questions: list[MissingTopic]


class StartIn(BaseModel):
    subject: str
    topic: str
    count: int = Field(5, ge=1, le=20)


class PracticeItem(BaseModel):
    question_id: int
    question_type: str
    question_text: str
    options: list[str] | None = None
    # Only once answered:
    your_answer: str | None = None
    answered: bool = False
    correct: bool | None = None
    correct_answer: str | None = None
    explanation: str | None = None


class QuizOut(BaseModel):
    id: int
    subject: str
    topic: str
    items: list[PracticeItem]


class AnswerIn(BaseModel):
    question_id: int
    answer: str = Field(..., max_length=5000)

    @field_validator("answer")
    @classmethod
    def not_blank(cls, v):
        if not v.strip():
            raise ValueError("Write an answer first")
        return v.strip()


class SelfMarkIn(BaseModel):
    question_id: int
    correct: bool


class SharedQuestion(BaseModel):
    id: int
    question_text: str
    question_type: str
    shared: bool
    in_unfinished_exam: bool


class SharedTopic(BaseModel):
    subject: str
    topic: str
    questions: list[SharedQuestion]


class ShareIn(BaseModel):
    question_ids: list[int] = Field(..., min_length=1, max_length=5000)
    shared: bool


# ── Helpers ──

def _key(subject: str | None, topic: str | None) -> tuple[str, str]:
    return (subject or "").strip().lower(), (topic or "").strip().lower()


def _held_back(db: Session) -> set[int]:
    """Questions in an exam that is not over for everyone."""
    still_writing = db.query(ExamSession.exam_id).filter(ExamSession.status.in_(OPEN))
    rows = db.query(ExamQuestion.question_id).join(Exam, Exam.id == ExamQuestion.exam_id).filter(
        Exam.status.in_(["draft", "scheduled", "active"]) | Exam.id.in_(still_writing))
    return {qid for (qid,) in rows}


def _options(q: Question) -> list[str] | None:
    try:
        opts = json.loads(q.options) if q.options else None
    except (TypeError, ValueError):
        return None
    return [str(o) for o in opts] if isinstance(opts, list) else None


def _correct_text(q: Question) -> str:
    correct, opts = (q.correct_answer or "").strip(), _options(q)
    if q.question_type == "mcq" and opts and correct not in opts and correct.isdigit() and int(correct) < len(opts):
        return opts[int(correct)]
    return correct


def _available(db: Session, student: User) -> dict[int, Question]:
    teachers = db.query(Exam.teacher_id).join(ExamAssignment, ExamAssignment.exam_id == Exam.id).filter(
        ExamAssignment.student_id == student.id)
    held = _held_back(db)
    rows = db.query(Question).filter(
        Question.practice_shared.is_(True), Question.is_deleted.is_(False), Question.teacher_id.in_(teachers)).all()
    return {q.id: q for q in rows if q.id not in held and (q.question_type != "mcq" or len(_options(q) or []) > 1)}


def practising_student(db: Session = Depends(get_db), user: User = Depends(require_student)) -> User:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for s in db.query(ExamSession).filter(ExamSession.student_id == user.id, ExamSession.status.in_(OPEN)).all():
        if ExamService.session_deadline(s, s.exam) > now:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="Practice is closed while you are writing an exam.")
    return user


def _own_quiz(db: Session, quiz_id: int, user: User) -> PracticeQuiz:
    quiz = db.query(PracticeQuiz).filter(PracticeQuiz.id == quiz_id, PracticeQuiz.student_id == user.id).first()
    if not quiz:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Practice quiz not found")
    return quiz


def _quiz_out(quiz: PracticeQuiz, available: dict[int, Question]) -> QuizOut:
    items = []
    for qid in quiz.question_ids:
        q = available.get(qid)
        if q is None:  # no longer shared, or now in an exam
            continue
        item = PracticeItem(question_id=q.id, question_type=q.question_type, question_text=q.question_text,
                            options=_options(q) if q.question_type == "mcq" else None)
        given = quiz.answers.get(str(qid))
        if given:
            item.answered = True
            item.your_answer = given["answer"]
            item.correct = given["correct"]
            item.correct_answer = _correct_text(q)
            item.explanation = q.explanation or None
        items.append(item)
    return QuizOut(id=quiz.id, subject=quiz.subject, topic=quiz.topic, items=items)


# ── Student ──

@router.get("/topics", response_model=PracticeTopics)
def practice_topics(db: Session = Depends(get_db), user: User = Depends(practising_student)):
    """Topics with shared questions, the student's weakest first."""
    groups: dict[tuple[str, str], list[Question]] = {}
    for q in _available(db, user).values():
        groups.setdefault(_key(q.subject, q.topic), []).append(q)
    mastery = {_key(t["subject"], t["topic"]): t for t in ExamService.get_topic_mastery(db, user)["topics"]}
    last: dict[tuple[str, str], LastPractice] = {}
    for quiz in db.query(PracticeQuiz).filter(PracticeQuiz.student_id == user.id).order_by(PracticeQuiz.id).all():
        if quiz.answers:
            last[_key(quiz.subject, quiz.topic)] = LastPractice(
                correct=sum(1 for a in quiz.answers.values() if a["correct"]), total=len(quiz.answers), at=quiz.created_at)
    topics = [PracticeTopic(
        subject=qs[0].subject.strip(), topic=qs[0].topic.strip(), questions=len(qs),
        exam_score=mastery[k]["average_score"] if k in mastery else None,
        status=mastery[k]["status"] if k in mastery else None, last=last.get(k),
    ) for k, qs in groups.items()]
    topics.sort(key=lambda t: (t.exam_score is None, t.exam_score or 0, t.subject.lower(), t.topic.lower()))
    return PracticeTopics(topics=topics, weak_without_questions=[
        MissingTopic(subject=t["subject"] or "", topic=t["topic"] or "")
        for k, t in mastery.items() if t["status"] == "weak" and k not in groups])


@router.post("", response_model=QuizOut, status_code=status.HTTP_201_CREATED)
def start_practice(data: StartIn, db: Session = Depends(get_db), user: User = Depends(practising_student)):
    """New questions first, then ones the student got wrong, then the rest."""
    key = _key(data.subject, data.topic)
    available = _available(db, user)
    pool = [q for q in available.values() if _key(q.subject, q.topic) == key]
    if not pool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="There are no practice questions on this topic right now.")
    before: dict[int, bool] = {}
    for quiz in db.query(PracticeQuiz).filter(PracticeQuiz.student_id == user.id).order_by(PracticeQuiz.id).all():
        before.update({int(qid): bool(a["correct"]) for qid, a in quiz.answers.items()})
    random.shuffle(pool)
    pool.sort(key=lambda q: 0 if q.id not in before else (2 if before[q.id] else 1))
    chosen = pool[:data.count]
    random.shuffle(chosen)
    quiz = PracticeQuiz(student_id=user.id, subject=chosen[0].subject.strip(), topic=chosen[0].topic.strip(),
                        question_ids=[q.id for q in chosen], answers={})
    db.add(quiz)
    db.commit()
    return _quiz_out(quiz, available)


@router.get("/{quiz_id}", response_model=QuizOut)
def get_practice(quiz_id: int, db: Session = Depends(get_db), user: User = Depends(practising_student)):
    return _quiz_out(_own_quiz(db, quiz_id, user), _available(db, user))


@router.post("/{quiz_id}/answer", response_model=QuizOut)
def answer_practice(quiz_id: int, data: AnswerIn, db: Session = Depends(get_db), user: User = Depends(practising_student)):
    """Check one answer and show the right one. The first answer stands."""
    quiz = _own_quiz(db, quiz_id, user)
    available = _available(db, user)
    q = available.get(data.question_id) if data.question_id in quiz.question_ids else None
    if q is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This question is no longer available for practice.")
    if str(q.id) not in quiz.answers:
        if q.question_type == "mcq":
            correct = grade_mcq(q, SimpleNamespace(answer_text=data.answer, selected_option=None), False)
        else:
            right, unsure = grade_written(data.answer, q.correct_answer)
            correct = True if right and not unsure else None
        quiz.answers = {**quiz.answers, str(q.id): {"answer": data.answer, "correct": correct}}
        db.commit()
    return _quiz_out(quiz, available)


@router.post("/{quiz_id}/self-mark", response_model=QuizOut)
def self_mark(quiz_id: int, data: SelfMarkIn, db: Session = Depends(get_db), user: User = Depends(practising_student)):
    """The student compares a written answer with the model answer."""
    quiz = _own_quiz(db, quiz_id, user)
    available = _available(db, user)
    given = quiz.answers.get(str(data.question_id))
    q = available.get(data.question_id)
    if not given or q is None or q.question_type == "mcq":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only written answers can be marked by you.")
    quiz.answers = {**quiz.answers, str(data.question_id): {**given, "correct": data.correct}}
    db.commit()
    return _quiz_out(quiz, available)


# ── Teacher ──

@teacher_router.get("", response_model=list[SharedTopic])
def sharing(db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    held = _held_back(db)
    groups: dict[tuple[str, str], SharedTopic] = {}
    for q in (db.query(Question).filter(Question.teacher_id == user.id, Question.is_deleted.is_(False))
              .order_by(Question.subject, Question.topic, Question.id).all()):
        t = groups.setdefault(_key(q.subject, q.topic), SharedTopic(subject=q.subject.strip(), topic=q.topic.strip(), questions=[]))
        t.questions.append(SharedQuestion(id=q.id, question_text=q.question_text, question_type=q.question_type,
                                          shared=bool(q.practice_shared), in_unfinished_exam=q.id in held))
    return list(groups.values())


@teacher_router.put("", response_model=list[SharedTopic])
def share(data: ShareIn, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    ids = set(data.question_ids)
    rows = [q for q in db.query(Question).filter(Question.teacher_id == user.id, Question.is_deleted.is_(False)).all() if q.id in ids]
    if len(rows) != len(ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="You can only share your own questions.")
    for q in rows:
        q.practice_shared = data.shared
    db.commit()
    return sharing(db, user)
