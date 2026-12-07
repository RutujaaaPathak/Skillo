"""The one place that decides whether an answer is right and what a session
scores. Student results, rankings, insights and teacher analytics all read
from here, so they always agree.

A session's score is stored on the session when it is submitted (or the
first time it is read after that), so dashboards do not re-grade every exam
on every page load.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher

from sqlalchemy.orm import Session

from app.models.exam import Exam, ExamQuestion, ExamSession, StudentAnswer

# Words that carry no meaning on their own when comparing written answers.
_STOPWORDS = frozenset(
    "a an the is are was were be been to of in on at for and or by with it its this that "
    "as from into than then so do does did can will would should".split()
)
# Written answers this similar to the model answer (character level) are
# taken as the same answer with a typo.
_TYPO_SIMILARITY = 0.9


def _words(text: str | None) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _norm(text: str | None) -> str:
    return (text or "").strip().lower()


@dataclass
class QuestionGrade:
    question_id: int
    marks: float
    earned: float
    answered: bool
    is_correct: bool
    # A written answer the auto-grader could not settle for certain: the
    # teacher should look at it (and can change the mark).
    needs_review: bool
    # The teacher set this question's mark by hand.
    teacher_marked: bool
    topic: str | None
    subject: str | None


@dataclass
class SessionGrade:
    total_questions: int
    answered_count: int
    correct_count: int
    total_marks: float
    earned_marks: float
    score_percentage: float
    pending_review_count: int
    questions: list[QuestionGrade] = field(default_factory=list)


def grade_mcq(question, answer: StudentAnswer, shuffle_options: bool) -> bool:
    correct = _norm(question.correct_answer)
    text = _norm(answer.answer_text)
    selected = _norm(answer.selected_option)
    if text and text == correct:
        return True
    # The option index is only meaningful when options were not shuffled.
    if not shuffle_options and selected and selected == correct:
        return True
    try:
        opts = json.loads(question.options) if question.options else []
    except (TypeError, ValueError):
        opts = []
    if not isinstance(opts, list):
        return False
    if correct.isdigit():
        idx = int(correct)
        if 0 <= idx < len(opts) and text and text == _norm(str(opts[idx])):
            return True
    if not shuffle_options and selected.isdigit():
        idx = int(selected)
        if 0 <= idx < len(opts) and _norm(str(opts[idx])) == correct:
            return True
    return False


def grade_written(student_answer: str | None, model_answer: str | None) -> tuple[bool, bool]:
    """Return (is_correct, needs_review) for a short or long answer.

    Exact wording (ignoring case and punctuation) is correct. A reworded
    answer that contains every key word of the model answer, or differs by a
    typo, is also marked correct but flagged for the teacher. Anything else
    is not awarded marks automatically and is flagged for review.
    """
    student = _words(student_answer)
    model = _words(model_answer)
    if not student:
        return False, False
    if student == model:
        return True, False
    key_words = {w for w in model if w not in _STOPWORDS}
    if key_words and key_words.issubset(set(student)):
        return True, True
    if model and SequenceMatcher(None, " ".join(student), " ".join(model)).ratio() >= _TYPO_SIMILARITY:
        return True, True
    return False, True


def keyword_report(student_answer: str | None, model_answer: str | None) -> dict:
    """What the marking screen shows next to a written answer: the auto
    check's verdict, which key words of the model answer it found, and a
    suggested share of the marks (0 to 1)."""
    student = _words(student_answer)
    key_words = list(dict.fromkeys(w for w in _words(model_answer) if w not in _STOPWORDS))
    found = [w for w in key_words if w in set(student)]
    missing = [w for w in key_words if w not in set(student)]
    if not student:
        verdict, share = "blank", 0.0
    else:
        is_correct, needs_review = grade_written(student_answer, model_answer)
        if is_correct and not needs_review:
            verdict, share = "exact", 1.0
        elif is_correct:
            verdict, share = "likely", 1.0
        else:
            verdict = "unsure"
            share = len(found) / len(key_words) if key_words else 0.0
    return {"verdict": verdict, "found": found, "missing": missing, "share": share}


def grade_session(db: Session, session: ExamSession, exam: Exam | None = None) -> SessionGrade:
    """Grade every question of the exam for this session (two queries)."""
    exam = exam or session.exam
    exam_questions = db.query(ExamQuestion).filter(ExamQuestion.exam_id == session.exam_id).all()
    answers = {
        a.question_id: a
        for a in db.query(StudentAnswer).filter(StudentAnswer.exam_session_id == session.id).all()
    }
    negative = exam.negative_marks_per_question if exam and exam.negative_marking_enabled else 0

    grades: list[QuestionGrade] = []
    for eq in exam_questions:
        q = eq.question
        if q is None:
            continue
        ans = answers.get(eq.question_id)
        answered = bool(ans and ((ans.answer_text or "").strip() or ans.selected_option))
        is_correct = needs_review = teacher_marked = False
        teacher_earned = None
        if answered:
            if q.question_type == "mcq":
                is_correct = grade_mcq(q, ans, bool(exam and exam.shuffle_options))
            elif ans.teacher_marks is not None:
                # The teacher's mark replaces the auto-grader's guess.
                teacher_marked = True
                teacher_earned = max(0.0, min(float(eq.marks), float(ans.teacher_marks)))
                is_correct = teacher_earned >= float(eq.marks)
            else:
                is_correct, needs_review = grade_written(ans.answer_text, q.correct_answer)
        if teacher_earned is not None:
            earned = teacher_earned
        elif is_correct:
            earned = float(eq.marks)
        elif answered and q.question_type == "mcq" and negative:
            # Negative marks only for a wrong choice, never for a written
            # answer that is waiting for the teacher.
            earned = -float(negative)
        else:
            earned = 0.0
        grades.append(QuestionGrade(
            question_id=eq.question_id, marks=float(eq.marks), earned=earned, answered=answered,
            is_correct=is_correct, needs_review=needs_review, teacher_marked=teacher_marked,
            topic=q.topic, subject=q.subject,
        ))

    total_marks = sum(g.marks for g in grades)
    earned_marks = sum(g.earned for g in grades)
    correct = sum(1 for g in grades if g.is_correct)
    # Unanswered questions count against the score: the denominator is the
    # whole paper, not just the questions the student attempted.
    if total_marks > 0:
        pct = earned_marks / total_marks * 100
    elif grades:
        pct = correct / len(grades) * 100
    else:
        pct = 0.0
    return SessionGrade(
        total_questions=len(grades),
        answered_count=sum(1 for g in grades if g.answered),
        correct_count=correct,
        total_marks=total_marks,
        earned_marks=round(earned_marks, 2),
        score_percentage=round(max(0.0, min(100.0, pct)), 2),
        pending_review_count=sum(1 for g in grades if g.needs_review),
        questions=grades,
    )


def store_grade(session: ExamSession, grade: SessionGrade) -> None:
    session.score_percentage = grade.score_percentage
    session.earned_marks = grade.earned_marks
    session.total_marks = grade.total_marks
    session.correct_count = grade.correct_count
    session.pending_review_count = grade.pending_review_count
    session.graded_at = datetime.now(timezone.utc).replace(tzinfo=None)


def ensure_graded(db: Session, sessions: list[ExamSession]) -> bool:
    """Grade and store any submitted session that has no stored score yet.
    Returns True when something was stored (the caller commits)."""
    changed = False
    for s in sessions:
        if s.status == "submitted" and s.graded_at is None:
            store_grade(s, grade_session(db, s))
            changed = True
    return changed


def backfill_grades(db: Session, limit: int = 500) -> int:
    """Store scores for submitted sessions graded before scores were saved."""
    pending = (
        db.query(ExamSession)
        .filter(ExamSession.status == "submitted", ExamSession.graded_at.is_(None))
        .limit(limit)
        .all()
    )
    if ensure_graded(db, pending):
        db.commit()
    return len(pending)
