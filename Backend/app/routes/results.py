"""Class results for the teacher: one summary per exam, every student's
mark, when students get to see their result, and an Excel download."""
import io
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func as sa_func
from sqlalchemy.orm import Session

from app.core.dependencies import require_teacher_or_admin
from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.exam import Exam, ExamAssignment, ExamQuestion, ExamSession
from app.models.risk_report import ProctorRiskReport
from app.models.user import User
from app.routes.marking import _own_exam
from app.services import notification_service as notices
from app.services.grading import ensure_graded, grade_session
from app.services.risk_service import integrity_from_risk

router = APIRouter(prefix="/teacher/results", tags=["Results"])

RELEASE_CHOICES = ("immediate", "hidden", "published")
REVIEW_CHOICES = ("none", "answers", "full")


def _release_state(exam: Exam) -> str:
    if (exam.results_release or "immediate") != "manual":
        return "immediate"
    return "published" if exam.results_published_at else "hidden"


def _latest_sessions(db: Session, exam_ids: list[int]) -> dict[tuple[int, int], ExamSession]:
    """Each student's session per exam: the submitted one if there is one,
    otherwise the newest."""
    if not exam_ids:
        return {}
    best: dict[tuple[int, int], ExamSession] = {}
    for s in db.query(ExamSession).filter(ExamSession.exam_id.in_(exam_ids)).order_by(ExamSession.id).all():
        key = (s.exam_id, s.student_id)
        cur = best.get(key)
        if cur is None or s.status == "submitted" or cur.status != "submitted":
            best[key] = s
    return best


# ── Schemas ──

class ResultsExam(BaseModel):
    exam_id: int
    title: str
    subject: str
    status: str
    start_time: datetime
    end_time: datetime
    assigned: int
    submitted: int
    to_mark: int
    average: float | None = None
    release: str  # immediate | hidden | published
    published_at: datetime | None = None


class StudentResult(BaseModel):
    student_id: int
    name: str
    roll_number: str | None = None
    email: str | None = None
    status: str  # submitted | in_progress | not_started
    rank: int | None = None
    earned_marks: float | None = None
    total_marks: float | None = None
    percentage: float | None = None
    passed: bool | None = None
    to_mark: int = 0
    integrity: float | None = None
    submitted_at: datetime | None = None


class ResultsSummary(BaseModel):
    assigned: int
    submitted: int
    in_progress: int
    not_started: int
    average: float | None = None
    highest: float | None = None
    lowest: float | None = None
    passed: int
    failed: int
    to_mark: int
    students_to_mark: int


class ResultsDetail(BaseModel):
    exam_id: int
    title: str
    subject: str
    status: str
    start_time: datetime
    end_time: datetime
    total_marks: int
    pass_mark: int
    pass_percentage: float
    release: str
    published_at: datetime | None = None
    answer_review: str = "none"
    summary: ResultsSummary
    students: list[StudentResult]


class ReleaseRequest(BaseModel):
    mode: str  # immediate | hidden | published


class ReleaseResponse(BaseModel):
    exam_id: int
    release: str
    published_at: datetime | None = None


# ── Building the class list ──

def _class_results(db: Session, exam: Exam, with_questions: bool = False):
    """(students, summary, per-question marks by student id)."""
    assignments = db.query(ExamAssignment).filter(ExamAssignment.exam_id == exam.id).all()
    student_ids = [a.student_id for a in assignments]
    users = {u.id: u for u in db.query(User).filter(User.id.in_(student_ids or [0])).all()}
    sessions = _latest_sessions(db, [exam.id])
    submitted = [s for s in sessions.values() if s.status == "submitted"]
    if ensure_graded(db, submitted):
        db.commit()
    risk = dict(
        db.query(ProctorRiskReport.exam_session_id, ProctorRiskReport.risk_score)
        .filter(ProctorRiskReport.exam_session_id.in_([s.id for s in submitted] or [0]))
        .all()
    )
    pass_pct = exam.pass_mark / exam.total_marks * 100 if exam.total_marks else 40.0

    rows: list[StudentResult] = []
    per_question: dict[int, dict[int, float]] = {}
    for a in assignments:
        u = users.get(a.student_id)
        s = sessions.get((exam.id, a.student_id))
        row = StudentResult(
            student_id=a.student_id,
            name=(u.name if u else None) or f"Student {a.student_id}",
            roll_number=getattr(u, "roll_number", None) if u else None,
            email=u.email if u else None,
            status="not_started" if s is None else ("submitted" if s.status == "submitted" else "in_progress"),
        )
        if s is not None and s.status == "submitted":
            pct = s.score_percentage
            row.earned_marks = s.earned_marks
            row.total_marks = s.total_marks
            row.percentage = round(pct, 2) if pct is not None else None
            row.passed = pct is not None and pct + 1e-9 >= pass_pct
            row.to_mark = s.pending_review_count or 0
            row.integrity = integrity_from_risk(risk.get(s.id))
            row.submitted_at = s.submitted_at or a.submitted_at
            if with_questions:
                per_question[a.student_id] = {g.question_id: g.earned for g in grade_session(db, s).questions}
        rows.append(row)

    # Rank by percentage; equal scores share a rank (1, 2, 2, 4).
    scored = sorted((r for r in rows if r.percentage is not None), key=lambda r: -r.percentage)
    for i, r in enumerate(scored):
        r.rank = scored[i - 1].rank if i and r.percentage == scored[i - 1].percentage else i + 1
    order = {"submitted": 0, "in_progress": 1, "not_started": 2}
    rows.sort(key=lambda r: (order[r.status], r.rank or 10**9, r.name.lower()))

    pcts = [r.percentage for r in scored]
    summary = ResultsSummary(
        assigned=len(rows),
        submitted=sum(r.status == "submitted" for r in rows),
        in_progress=sum(r.status == "in_progress" for r in rows),
        not_started=sum(r.status == "not_started" for r in rows),
        average=round(sum(pcts) / len(pcts), 2) if pcts else None,
        highest=max(pcts) if pcts else None,
        lowest=min(pcts) if pcts else None,
        passed=sum(r.passed is True for r in rows),
        failed=sum(r.passed is False for r in rows),
        to_mark=sum(r.to_mark for r in rows),
        students_to_mark=sum(r.to_mark > 0 for r in rows),
    )
    return rows, summary, per_question


# ── Endpoints ──

@router.get("/exams", response_model=list[ResultsExam])
def list_exams(db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """Exams that have (or will have) results: everything but drafts and
    cancelled ones, newest first."""
    q = db.query(Exam).filter(Exam.status.notin_(["draft", "cancelled"]))
    if user.role != "admin":
        q = q.filter(Exam.teacher_id == user.id)
    exams = q.order_by(Exam.start_time.desc()).all()
    ids = [e.id for e in exams]
    assigned = dict(
        db.query(ExamAssignment.exam_id, sa_func.count(ExamAssignment.id))
        .filter(ExamAssignment.exam_id.in_(ids or [0]))
        .group_by(ExamAssignment.exam_id).all()
    )
    submitted = [s for s in _latest_sessions(db, ids).values() if s.status == "submitted"]
    if ensure_graded(db, submitted):
        db.commit()
    by_exam: dict[int, list[ExamSession]] = {}
    for s in submitted:
        by_exam.setdefault(s.exam_id, []).append(s)

    out = []
    for e in exams:
        subs = by_exam.get(e.id, [])
        pcts = [s.score_percentage for s in subs if s.score_percentage is not None]
        out.append(ResultsExam(
            exam_id=e.id, title=e.title, subject=e.subject, status=e.status,
            start_time=e.start_time, end_time=e.end_time,
            assigned=assigned.get(e.id, 0), submitted=len(subs),
            to_mark=sum(s.pending_review_count or 0 for s in subs),
            average=round(sum(pcts) / len(pcts), 2) if pcts else None,
            release=_release_state(e), published_at=e.results_published_at,
        ))
    return out


@router.get("/exams/{exam_id}", response_model=ResultsDetail)
def exam_results(exam_id: int, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    exam = _own_exam(db, exam_id, user)
    rows, summary, _ = _class_results(db, exam)
    pass_mark = exam.pass_mark
    return ResultsDetail(
        exam_id=exam.id, title=exam.title, subject=exam.subject, status=exam.status,
        start_time=exam.start_time, end_time=exam.end_time,
        total_marks=exam.total_marks, pass_mark=pass_mark,
        pass_percentage=round(pass_mark / exam.total_marks * 100, 2) if exam.total_marks else 40.0,
        release=_release_state(exam), published_at=exam.results_published_at,
        answer_review=exam.answer_review or "none",
        summary=summary, students=rows,
    )


@router.put("/exams/{exam_id}/release", response_model=ReleaseResponse)
def set_release(exam_id: int, body: ReleaseRequest, db: Session = Depends(get_db),
                user: User = Depends(require_teacher_or_admin)):
    """immediate: students see their result as soon as they submit.
    hidden: nobody sees it until the teacher publishes.
    published: everyone who submitted sees it now."""
    if body.mode not in RELEASE_CHOICES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"mode must be one of: {', '.join(RELEASE_CHOICES)}")
    exam = _own_exam(db, exam_id, user)
    if exam.status in ("draft", "cancelled"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"A {exam.status} exam has no results to release.")
    before = _release_state(exam)
    if body.mode != before:
        if body.mode == "immediate":
            exam.results_release, exam.results_published_at = "immediate", None
        elif body.mode == "hidden":
            exam.results_release, exam.results_published_at = "manual", None
        else:
            exam.results_release = "manual"
            exam.results_published_at = datetime.now(timezone.utc).replace(tzinfo=None)
        if body.mode == "hidden":
            notices.clear(db, exam.id, (notices.RESULTS, notices.MARKED))
        elif before == "hidden":
            notices.results_published(db, exam, [sid for (sid,) in db.query(ExamSession.student_id).filter(
                ExamSession.exam_id == exam.id, ExamSession.status == "submitted").all()])
        db.add(AuditLog(user_id=user.id, action="exam_results_release",
                        details=f"Exam '{exam.title}' (id={exam.id}): results {before} -> {body.mode}"))
        db.commit()
        db.refresh(exam)
    return ReleaseResponse(exam_id=exam.id, release=_release_state(exam), published_at=exam.results_published_at)


class AnswerReviewRequest(BaseModel):
    mode: str  # none | answers | full


@router.put("/exams/{exam_id}/answer-review")
def set_answer_review(exam_id: int, body: AnswerReviewRequest, db: Session = Depends(get_db),
                      user: User = Depends(require_teacher_or_admin)):
    """none: students see their score only. answers: also their own answer and
    mark for every question. full: also the correct answers and explanations.
    Students see any of it only once their result is released."""
    if body.mode not in REVIEW_CHOICES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"mode must be one of: {', '.join(REVIEW_CHOICES)}")
    exam = _own_exam(db, exam_id, user)
    before = exam.answer_review or "none"
    if body.mode != before:
        exam.answer_review = body.mode
        db.add(AuditLog(user_id=user.id, action="exam_answer_review",
                        details=f"Exam '{exam.title}' (id={exam.id}): answer review {before} -> {body.mode}"))
        db.commit()
    return {"exam_id": exam.id, "answer_review": exam.answer_review}


def _filename(title: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower() or "exam"
    return f"{slug[:60]}-results.xlsx"


@router.get("/exams/{exam_id}/export")
def export_results(exam_id: int, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """The class results as an Excel file: one row per student, with the
    marks for every question, and a summary sheet."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    exam = _own_exam(db, exam_id, user)
    rows, summary, per_question = _class_results(db, exam, with_questions=True)
    links = (
        db.query(ExamQuestion).filter(ExamQuestion.exam_id == exam.id)
        .order_by(ExamQuestion.order_index, ExamQuestion.id).all()
    )
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="E8EEF7")
    status_text = {"submitted": "Submitted", "in_progress": "Started, not submitted", "not_started": "Not started"}

    wb = Workbook()
    ws = wb.active
    ws.title = "Results"
    ws.append([exam.title])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"{exam.subject} • {exam.start_time:%d %b %Y} • {exam.total_marks} marks • pass mark {exam.pass_mark}"])
    ws.append([])
    header = ["Rank", "Student", "Roll number", "Email", "Status", "Marks", "Out of", "Percentage",
              "Result", "Answers to mark", "Integrity %", "Submitted at (UTC)"]
    header += [f"Q{i} ({link.marks})" for i, link in enumerate(links, start=1)]
    ws.append(header)
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.font, cell.fill = bold, head_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)

    for r in rows:
        done = r.status == "submitted"
        line = [
            r.rank, r.name, r.roll_number or "", r.email or "", status_text[r.status],
            r.earned_marks if done else None, r.total_marks if done else None,
            (r.percentage / 100) if done and r.percentage is not None else None,
            ("Pass" if r.passed else "Fail") if done else "",
            r.to_mark if done else None, r.integrity if done else None,
            r.submitted_at.replace(tzinfo=None) if r.submitted_at else None,
        ]
        marks = per_question.get(r.student_id, {})
        line += [marks.get(link.question_id) if done else None for link in links]
        ws.append(line)
        ws.cell(row=ws.max_row, column=8).number_format = "0.0%"
        ws.cell(row=ws.max_row, column=12).number_format = "dd mmm yyyy hh:mm"

    widths = [7, 26, 14, 30, 22, 9, 9, 12, 9, 16, 12, 18] + [10] * len(links)
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=header_row + 1, column=3)
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(header))}{ws.max_row}"

    sm = wb.create_sheet("Summary")
    pairs = [
        ("Exam", exam.title), ("Subject", exam.subject),
        ("Date", exam.start_time.strftime("%d %b %Y %H:%M") + " UTC"),
        ("Total marks", exam.total_marks), ("Pass mark", exam.pass_mark),
        ("Students assigned", summary.assigned), ("Submitted", summary.submitted),
        ("Started, not submitted", summary.in_progress), ("Not started", summary.not_started),
        ("Average %", summary.average), ("Highest %", summary.highest), ("Lowest %", summary.lowest),
        ("Passed", summary.passed), ("Failed", summary.failed),
        ("Written answers still to mark", summary.to_mark),
        ("Students can see results", {"immediate": "Yes, right after submitting", "hidden": "No, not published yet",
                                      "published": "Yes, published"}[_release_state(exam)]),
    ]
    for k, v in pairs:
        sm.append([k, v])
        sm.cell(row=sm.max_row, column=1).font = bold
    sm.column_dimensions["A"].width = 30
    sm.column_dimensions["B"].width = 40
    if summary.to_mark:
        sm.append([])
        sm.append(["Note", "Some written answers are not marked yet, so those scores may still change."])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{_filename(exam.title)}"'},
    )
