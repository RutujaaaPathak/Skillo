"""Teacher marking of written (short and long) answers.

The auto-grader settles exact answers and flags the rest "for review". These
endpoints let the teacher go through one question at a time across all
students, set a mark (and an optional comment), and have the student's score
recalculated straight away.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import require_teacher_or_admin
from app.database import get_db
from app.models.exam import Exam, ExamQuestion, ExamSession, StudentAnswer
from app.models.user import User
from app.services import notification_service as notices
from app.services.grading import grade_session, keyword_report, store_grade

router = APIRouter(prefix="/teacher/marking", tags=["Marking"])


def _is_written(question) -> bool:
    return question is not None and question.question_type != "mcq"


def _own_exam(db: Session, exam_id: int, user: User) -> Exam:
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam or (user.role != "admin" and exam.teacher_id != user.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    return exam


def _submitted_sessions(db: Session, exam_ids: list[int]) -> list[ExamSession]:
    """The latest submitted session of each student, per exam."""
    if not exam_ids:
        return []
    sessions = (
        db.query(ExamSession)
        .filter(ExamSession.exam_id.in_(exam_ids), ExamSession.status == "submitted")
        .order_by(ExamSession.id)
        .all()
    )
    latest = {(s.exam_id, s.assignment_id): s for s in sessions}
    return list(latest.values())


def _answered(ans: StudentAnswer) -> bool:
    return bool((ans.answer_text or "").strip())


def _to_mark(ans: StudentAnswer, question) -> bool:
    """Needs the teacher: answered, not yet marked by hand, and the auto
    check could not settle it for certain."""
    if not _answered(ans) or ans.teacher_marks is not None:
        return False
    return keyword_report(ans.answer_text, question.correct_answer)["verdict"] != "exact"


def _written_answers(db: Session, sessions: list[ExamSession]) -> list[StudentAnswer]:
    if not sessions:
        return []
    return (
        db.query(StudentAnswer)
        .filter(StudentAnswer.exam_session_id.in_([s.id for s in sessions]))
        .all()
    )


# ── Schemas ──

class MarkingExam(BaseModel):
    exam_id: int
    title: str
    subject: str
    end_time: datetime
    submitted_count: int
    written_questions: int
    to_mark: int
    marked: int


class MarkingQuestion(BaseModel):
    question_id: int
    number: int
    question_text: str
    question_type: str
    max_marks: float
    model_answer: str | None = None
    explanation: str | None = None
    topic: str | None = None
    answered: int
    to_mark: int
    marked: int


class MarkingExamDetail(BaseModel):
    exam_id: int
    title: str
    subject: str
    submitted_count: int
    questions: list[MarkingQuestion]


class MarkingAnswer(BaseModel):
    answer_id: int
    student_id: int
    student_name: str
    roll_number: str | None = None
    answer_text: str | None = None
    word_count: int
    auto_verdict: str          # exact | likely | unsure | blank
    key_words_found: list[str]
    key_words_missing: list[str]
    suggested_marks: float
    teacher_marks: float | None = None
    teacher_comment: str | None = None
    marked_at: datetime | None = None
    to_mark: bool


class MarkingAnswers(BaseModel):
    question: MarkingQuestion
    answers: list[MarkingAnswer]


class MarkRequest(BaseModel):
    # None clears the teacher's mark and goes back to the auto-grader.
    marks: float | None = Field(default=None, ge=0)
    comment: str | None = Field(default=None, max_length=2000)


class MarkResponse(BaseModel):
    answer: MarkingAnswer
    session_score_percentage: float | None
    session_earned_marks: float | None
    session_pending_review: int


# ── Helpers that build responses ──

def _question_summary(eq: ExamQuestion, number: int, answers: list[StudentAnswer]) -> MarkingQuestion:
    q = eq.question
    mine = [a for a in answers if a.question_id == eq.question_id]
    return MarkingQuestion(
        question_id=q.id,
        number=number,
        question_text=q.question_text,
        question_type=q.question_type,
        max_marks=float(eq.marks),
        model_answer=q.correct_answer,
        explanation=q.explanation,
        topic=q.topic,
        answered=sum(1 for a in mine if _answered(a)),
        to_mark=sum(1 for a in mine if _to_mark(a, q)),
        marked=sum(1 for a in mine if a.teacher_marks is not None),
    )


def _answer_view(ans: StudentAnswer, eq: ExamQuestion, student: User | None) -> MarkingAnswer:
    report = keyword_report(ans.answer_text, eq.question.correct_answer)
    max_marks = float(eq.marks)
    # Suggest in half marks, the step teachers usually mark in.
    suggested = round(report["share"] * max_marks * 2) / 2
    return MarkingAnswer(
        answer_id=ans.id,
        student_id=ans.student_id,
        student_name=student.name if student else f"Student {ans.student_id}",
        roll_number=getattr(student, "roll_number", None) if student else None,
        answer_text=ans.answer_text,
        word_count=ans.word_count or len((ans.answer_text or "").split()),
        auto_verdict=report["verdict"],
        key_words_found=report["found"],
        key_words_missing=report["missing"],
        suggested_marks=suggested,
        teacher_marks=ans.teacher_marks,
        teacher_comment=ans.teacher_comment,
        marked_at=ans.marked_at,
        to_mark=_to_mark(ans, eq.question),
    )


def _written_exam_questions(db: Session, exam_id: int) -> list[tuple[int, ExamQuestion]]:
    """(paper number, exam question) for each written question, in paper order."""
    eqs = (
        db.query(ExamQuestion)
        .filter(ExamQuestion.exam_id == exam_id)
        .order_by(ExamQuestion.order_index, ExamQuestion.id)
        .all()
    )
    return [(i + 1, eq) for i, eq in enumerate(eqs) if _is_written(eq.question)]


# ── Endpoints ──

@router.get("/exams", response_model=list[MarkingExam])
def list_exams_to_mark(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    """The teacher's exams that have submitted papers with written questions."""
    exams = db.query(Exam).filter(Exam.teacher_id == current_user.id).all()
    sessions = _submitted_sessions(db, [e.id for e in exams])
    answers = _written_answers(db, sessions)
    result = []
    for exam in exams:
        exam_sessions = [s for s in sessions if s.exam_id == exam.id]
        if not exam_sessions:
            continue
        written = {eq.question_id: eq for _, eq in _written_exam_questions(db, exam.id)}
        if not written:
            continue
        session_ids = {s.id for s in exam_sessions}
        mine = [a for a in answers if a.exam_session_id in session_ids and a.question_id in written]
        result.append(MarkingExam(
            exam_id=exam.id,
            title=exam.title,
            subject=exam.subject,
            end_time=exam.end_time,
            submitted_count=len(exam_sessions),
            written_questions=len(written),
            to_mark=sum(1 for a in mine if _to_mark(a, written[a.question_id].question)),
            marked=sum(1 for a in mine if a.teacher_marks is not None),
        ))
    # Most work first, then the most recent exam.
    result.sort(key=lambda e: (-e.to_mark, -e.end_time.timestamp()))
    return result


@router.get("/exams/{exam_id}", response_model=MarkingExamDetail)
def get_exam_for_marking(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    exam = _own_exam(db, exam_id, current_user)
    sessions = _submitted_sessions(db, [exam.id])
    answers = _written_answers(db, sessions)
    return MarkingExamDetail(
        exam_id=exam.id,
        title=exam.title,
        subject=exam.subject,
        submitted_count=len(sessions),
        questions=[_question_summary(eq, n, answers) for n, eq in _written_exam_questions(db, exam.id)],
    )


@router.get("/exams/{exam_id}/questions/{question_id}/answers", response_model=MarkingAnswers)
def get_answers_for_question(
    exam_id: int,
    question_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    """Every student's answer to one written question. Answers still to mark
    come first; blank answers come last."""
    exam = _own_exam(db, exam_id, current_user)
    found = [(n, eq) for n, eq in _written_exam_questions(db, exam.id) if eq.question_id == question_id]
    if not found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Written question not found in this exam")
    number, eq = found[0]
    sessions = _submitted_sessions(db, [exam.id])
    answers = [a for a in _written_answers(db, sessions) if a.question_id == question_id]
    students = {u.id: u for u in db.query(User).filter(User.id.in_([a.student_id for a in answers] or [0])).all()}
    views = [_answer_view(a, eq, students.get(a.student_id)) for a in answers]
    views.sort(key=lambda v: (not v.to_mark, v.auto_verdict == "blank", (v.roll_number or ""), v.student_name.lower()))
    return MarkingAnswers(question=_question_summary(eq, number, answers), answers=views)


@router.put("/answers/{answer_id}", response_model=MarkResponse)
def mark_answer(
    answer_id: int,
    body: MarkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    ans = db.query(StudentAnswer).filter(StudentAnswer.id == answer_id).first()
    if not ans:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Answer not found")
    exam = _own_exam(db, ans.exam_id, current_user)
    session = db.query(ExamSession).filter(ExamSession.id == ans.exam_session_id).first()
    if not session or session.status != "submitted":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This paper has not been submitted yet")
    eq = db.query(ExamQuestion).filter(
        ExamQuestion.exam_id == exam.id, ExamQuestion.question_id == ans.question_id,
    ).first()
    if not eq or not _is_written(eq.question):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only written answers can be marked by hand")
    if body.marks is not None and body.marks > eq.marks:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"This question is out of {eq.marks} marks",
        )
    if body.marks is not None and not _answered(ans) and body.marks > 0:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A blank answer cannot get marks")

    comment = (body.comment or "").strip() or None
    changed = (body.marks, comment) != (ans.teacher_marks, ans.teacher_comment)
    ans.teacher_marks = body.marks
    ans.teacher_comment = comment
    if body.marks is None and comment is None:
        ans.marked_by = ans.marked_at = None
    else:
        ans.marked_by = current_user.id
        ans.marked_at = datetime.now(timezone.utc).replace(tzinfo=None)

    # Re-score the paper so every screen shows the new mark at once.
    store_grade(session, grade_session(db, session, exam))
    # While results are hidden the student hears once, when they are published.
    if changed and ans.marked_at and exam.results_visible:
        notices.answers_marked(db, exam, ans.student_id, session.score_percentage, session.pending_review_count or 0)
    db.commit()
    db.refresh(ans)
    student = db.query(User).filter(User.id == ans.student_id).first()
    return MarkResponse(
        answer=_answer_view(ans, eq, student),
        session_score_percentage=session.score_percentage,
        session_earned_marks=session.earned_marks,
        session_pending_review=session.pending_review_count or 0,
    )
