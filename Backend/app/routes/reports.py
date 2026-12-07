"""Teaching reports across a teacher's exams: how the class is doing over
time, which questions and topics students struggle with, and which students
need help. Everything is worked out from the stored grades, with the same
grader the students' own results use."""
import io
import re
from collections import defaultdict
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import require_teacher_or_admin
from app.database import get_db
from app.models.exam import Exam, ExamQuestion, ExamSession
from app.models.question import Question
from app.models.risk_report import ProctorRiskReport
from app.models.user import User
from app.routes.results import _latest_sessions
from app.services.grading import ensure_graded, grade_session
from app.services.risk_service import integrity_from_risk

router = APIRouter(prefix="/teacher/reports", tags=["Reports"])

NO_TOPIC = "No topic"
DROP_POINTS = 15  # a fall this big from one exam to the next is worth a look


def _level(avg: float | None) -> str:
    # Same bands as the students' own topic mastery.
    if avg is None:
        return "unknown"
    return "strong" if avg >= 75 else ("average" if avg >= 40 else "weak")


def _avg(values) -> float | None:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 2) if values else None


# ── Schemas ──

class ReportExamOption(BaseModel):
    exam_id: int
    title: str
    subject: str
    start_time: datetime
    papers: int


class ReportSummary(BaseModel):
    exams: int
    papers: int
    students: int
    average: float | None = None
    pass_rate: float | None = None
    needs_help: int
    integrity: float | None = None


class TrendPoint(BaseModel):
    exam_id: int
    title: str
    subject: str
    start_time: datetime
    papers: int
    average: float | None = None
    pass_rate: float | None = None
    pass_percentage: float


class TopicReport(BaseModel):
    topic: str
    subject: str | None = None
    average: float | None = None
    questions: int
    answers: int
    students: int
    level: str


class QuestionReport(BaseModel):
    question_id: int
    text: str
    question_type: str
    topic: str
    exams: list[str]
    attempts: int
    success: float | None = None  # average share of the marks earned, in %
    blank: float  # % of papers that left it empty
    to_mark: int


class StudentReport(BaseModel):
    student_id: int
    name: str
    roll_number: str | None = None
    email: str | None = None
    exams_taken: int
    average: float | None = None
    latest: float | None = None
    change: float | None = None
    passed: int
    failed: int
    weakest_topic: str | None = None
    integrity: float | None = None
    needs_help: bool
    reasons: list[str]


class ReportOverview(BaseModel):
    subjects: list[str]
    exam_options: list[ReportExamOption]
    summary: ReportSummary
    trend: list[TrendPoint]
    topics: list[TopicReport]
    questions: list[QuestionReport]
    students: list[StudentReport]


class StudentExamPoint(BaseModel):
    exam_id: int
    title: str
    subject: str
    start_time: datetime
    score: float | None = None
    class_average: float | None = None
    passed: bool | None = None


class StudentDetail(BaseModel):
    student_id: int
    name: str
    history: list[StudentExamPoint]
    topics: list[TopicReport]


# ── Gathering ──

def _teacher_exams(db: Session, user: User, subject: str | None = None) -> list[Exam]:
    q = db.query(Exam).filter(Exam.status.notin_(["draft", "cancelled"]))
    if user.role != "admin":
        q = q.filter(Exam.teacher_id == user.id)
    if subject:
        q = q.filter(Exam.subject == subject)
    return q.order_by(Exam.start_time).all()


class _Data:
    """Every submitted paper in the chosen exams, graded per question."""

    def __init__(self, db: Session, exams: list[Exam]):
        self.exams = {e.id: e for e in exams}
        sessions = [s for s in _latest_sessions(db, list(self.exams)).values() if s.status == "submitted"]
        if ensure_graded(db, sessions):
            db.commit()
        self.sessions: list[ExamSession] = sessions
        self.grades = {s.id: grade_session(db, s).questions for s in sessions}
        ids = {g.question_id for gs in self.grades.values() for g in gs}
        self.questions = {q.id: q for q in db.query(Question).filter(Question.id.in_(ids or [0])).all()}
        self.users = {u.id: u for u in db.query(User).filter(User.id.in_({s.student_id for s in sessions} or [0])).all()}
        self.risk = dict(
            db.query(ProctorRiskReport.exam_session_id, ProctorRiskReport.risk_score)
            .filter(ProctorRiskReport.exam_session_id.in_([s.id for s in sessions] or [0])).all()
        )
        exam_titles = defaultdict(list)
        for link in db.query(ExamQuestion).filter(ExamQuestion.exam_id.in_(list(self.exams) or [0])).all():
            exam_titles[link.question_id].append(self.exams[link.exam_id].title)
        self.exam_titles = exam_titles

    def pass_pct(self, exam: Exam) -> float:
        return exam.pass_mark / exam.total_marks * 100 if exam.total_marks else 40.0

    def passed(self, s: ExamSession) -> bool | None:
        if s.score_percentage is None:
            return None
        return s.score_percentage + 1e-9 >= self.pass_pct(self.exams[s.exam_id])

    def topic_of(self, g) -> str:
        return (g.topic or "").strip() or NO_TOPIC

    def topics(self, sessions: list[ExamSession]) -> list[TopicReport]:
        acc = defaultdict(lambda: {"earned": 0.0, "marks": 0.0, "answers": 0, "questions": set(),
                                   "students": set(), "subject": None})
        for s in sessions:
            for g in self.grades[s.id]:
                t = acc[self.topic_of(g)]
                t["earned"] += g.earned
                t["marks"] += g.marks
                t["answers"] += 1
                t["questions"].add(g.question_id)
                t["students"].add(s.student_id)
                t["subject"] = t["subject"] or g.subject
        out = []
        for name, t in acc.items():
            avg = round(t["earned"] / t["marks"] * 100, 2) if t["marks"] else None
            out.append(TopicReport(topic=name, subject=t["subject"], average=avg, questions=len(t["questions"]),
                                   answers=t["answers"], students=len(t["students"]), level=_level(avg)))
        out.sort(key=lambda t: (t.average if t.average is not None else 101, t.topic.lower()))
        return out


def _overview(db: Session, user: User, subject: str | None, exam_id: int | None) -> ReportOverview:
    all_exams = _teacher_exams(db, user)
    subjects = sorted({e.subject for e in all_exams})
    pool = [e for e in all_exams if (not subject or e.subject == subject)]
    if exam_id is not None:
        pool = [e for e in pool if e.id == exam_id]
        if not pool:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    data = _Data(db, pool)
    by_exam = defaultdict(list)
    by_student = defaultdict(list)
    for s in data.sessions:
        by_exam[s.exam_id].append(s)
        by_student[s.student_id].append(s)

    # The exam picker lists every exam in the subject, with its paper count.
    in_subject = [e for e in reversed(all_exams) if (not subject or e.subject == subject)]
    papers_per_exam = defaultdict(int)
    for s in _latest_sessions(db, [e.id for e in in_subject]).values():
        if s.status == "submitted":
            papers_per_exam[s.exam_id] += 1
    options = [ReportExamOption(exam_id=e.id, title=e.title, subject=e.subject, start_time=e.start_time,
                                papers=papers_per_exam.get(e.id, 0)) for e in in_subject]

    # Class progress, one point per exam that has papers.
    trend = []
    for e in pool:
        subs = by_exam.get(e.id, [])
        if not subs:
            continue
        verdicts = [data.passed(s) for s in subs if data.passed(s) is not None]
        trend.append(TrendPoint(
            exam_id=e.id, title=e.title, subject=e.subject, start_time=e.start_time, papers=len(subs),
            average=_avg(s.score_percentage for s in subs),
            pass_rate=round(sum(verdicts) / len(verdicts) * 100, 2) if verdicts else None,
            pass_percentage=round(data.pass_pct(e), 2),
        ))

    # Questions, hardest first.
    qacc = defaultdict(lambda: {"earned": 0.0, "marks": 0.0, "attempts": 0, "blank": 0, "to_mark": 0, "topic": None})
    for s in data.sessions:
        for g in data.grades[s.id]:
            q = qacc[g.question_id]
            q["earned"] += g.earned
            q["marks"] += g.marks
            q["attempts"] += 1
            q["blank"] += 0 if g.answered else 1
            q["to_mark"] += 1 if g.needs_review else 0
            q["topic"] = data.topic_of(g)
    questions = []
    for qid, q in qacc.items():
        src = data.questions.get(qid)
        questions.append(QuestionReport(
            question_id=qid,
            text=src.question_text if src else f"Question {qid}",
            question_type=src.question_type if src else "unknown",
            topic=q["topic"] or NO_TOPIC,
            exams=sorted(set(data.exam_titles.get(qid, []))),
            attempts=q["attempts"],
            success=round(q["earned"] / q["marks"] * 100, 2) if q["marks"] else None,
            blank=round(q["blank"] / q["attempts"] * 100, 2) if q["attempts"] else 0.0,
            to_mark=q["to_mark"],
        ))
    questions.sort(key=lambda q: (q.success if q.success is not None else 101, -q.attempts, q.question_id))

    # Students, those who need help first.
    students = []
    for sid, subs in by_student.items():
        subs.sort(key=lambda s: (data.exams[s.exam_id].start_time, s.id))
        scores = [s.score_percentage for s in subs if s.score_percentage is not None]
        verdicts = [data.passed(s) for s in subs]
        latest = scores[-1] if scores else None
        change = round(scores[-1] - scores[-2], 2) if len(scores) >= 2 else None
        average = _avg(scores)
        reasons = []
        if average is not None and average < 40:
            reasons.append("Average below 40%")
        if verdicts and verdicts[-1] is False:
            reasons.append("Failed the latest exam")
        if change is not None and change <= -DROP_POINTS:
            reasons.append(f"Dropped {abs(round(change))} points since the exam before")
        weak = [t for t in data.topics(subs) if t.average is not None]
        u = data.users.get(sid)
        students.append(StudentReport(
            student_id=sid,
            name=(u.name if u else None) or f"Student {sid}",
            roll_number=getattr(u, "roll_number", None) if u else None,
            email=u.email if u else None,
            exams_taken=len(subs), average=average, latest=latest, change=change,
            passed=sum(v is True for v in verdicts), failed=sum(v is False for v in verdicts),
            weakest_topic=weak[0].topic if weak and weak[0].average < 75 else None,
            integrity=_avg(integrity_from_risk(data.risk.get(s.id)) for s in subs),
            needs_help=bool(reasons), reasons=reasons,
        ))
    students.sort(key=lambda r: (not r.needs_help, r.average if r.average is not None else 101, r.name.lower()))

    all_scores = [s.score_percentage for s in data.sessions if s.score_percentage is not None]
    verdicts = [v for v in (data.passed(s) for s in data.sessions) if v is not None]
    summary = ReportSummary(
        exams=len(trend), papers=len(data.sessions), students=len(by_student),
        average=_avg(all_scores),
        pass_rate=round(sum(verdicts) / len(verdicts) * 100, 2) if verdicts else None,
        needs_help=sum(r.needs_help for r in students),
        integrity=_avg(integrity_from_risk(data.risk.get(s.id)) for s in data.sessions),
    )
    return ReportOverview(subjects=subjects, exam_options=options, summary=summary, trend=trend,
                          topics=data.topics(data.sessions), questions=questions, students=students)


# ── Endpoints ──

@router.get("/overview", response_model=ReportOverview)
def overview(subject: str | None = Query(None), exam_id: int | None = Query(None),
             db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    return _overview(db, user, subject or None, exam_id)


@router.get("/students/{student_id}", response_model=StudentDetail)
def student_detail(student_id: int, subject: str | None = Query(None),
                   db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """One student's scores in this teacher's exams, next to the class average."""
    exams = _teacher_exams(db, user, subject or None)
    data = _Data(db, exams)
    mine = [s for s in data.sessions if s.student_id == student_id]
    if not mine:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No papers from this student in your exams")
    by_exam = defaultdict(list)
    for s in data.sessions:
        by_exam[s.exam_id].append(s)
    mine.sort(key=lambda s: (data.exams[s.exam_id].start_time, s.id))
    history = []
    for s in mine:
        e = data.exams[s.exam_id]
        history.append(StudentExamPoint(
            exam_id=e.id, title=e.title, subject=e.subject, start_time=e.start_time,
            score=round(s.score_percentage, 2) if s.score_percentage is not None else None,
            class_average=_avg(x.score_percentage for x in by_exam[e.id]),
            passed=data.passed(s),
        ))
    u = data.users.get(student_id)
    return StudentDetail(student_id=student_id, name=(u.name if u else None) or f"Student {student_id}",
                         history=history, topics=data.topics(mine))


@router.get("/export")
def export(subject: str | None = Query(None), exam_id: int | None = Query(None),
           db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """The report as an Excel file: exams, students, topics and questions."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    rep = _overview(db, user, subject or None, exam_id)
    bold = Font(bold=True)
    fill = PatternFill("solid", fgColor="E8EEF7")
    pct = lambda v: None if v is None else v / 100  # noqa: E731 - shown as % in Excel

    wb = Workbook()
    sheets = [
        ("Exams", ["Exam", "Subject", "Date (UTC)", "Papers", "Average", "Pass rate", "Pass mark"],
         [[t.title, t.subject, t.start_time, t.papers, pct(t.average), pct(t.pass_rate), pct(t.pass_percentage)]
          for t in rep.trend], {5: "0.0%", 6: "0.0%", 7: "0.0%", 3: "dd mmm yyyy"}),
        ("Students", ["Student", "Roll number", "Email", "Exams taken", "Average", "Latest", "Change (points)",
                      "Passed", "Failed", "Weakest topic", "Integrity %", "Needs help", "Why"],
         [[s.name, s.roll_number or "", s.email or "", s.exams_taken, pct(s.average), pct(s.latest), s.change,
           s.passed, s.failed, s.weakest_topic or "", s.integrity, "Yes" if s.needs_help else "", "; ".join(s.reasons)]
          for s in rep.students], {5: "0.0%", 6: "0.0%"}),
        ("Topics", ["Topic", "Subject", "Average", "Level", "Questions", "Answers", "Students"],
         [[t.topic, t.subject or "", pct(t.average), t.level, t.questions, t.answers, t.students] for t in rep.topics],
         {3: "0.0%"}),
        ("Questions", ["Question", "Type", "Topic", "Exams", "Papers", "Marks earned", "Left blank", "Still to mark"],
         [[q.text, q.question_type.replace("_", " "), q.topic, ", ".join(q.exams), q.attempts, pct(q.success),
           pct(q.blank), q.to_mark] for q in rep.questions], {6: "0.0%", 7: "0.0%"}),
    ]
    widths = {"Exams": [34, 18, 14, 9, 10, 10, 10],
              "Students": [26, 14, 30, 12, 10, 10, 14, 9, 9, 22, 12, 11, 44],
              "Topics": [28, 18, 10, 10, 11, 10, 10],
              "Questions": [60, 14, 22, 30, 9, 13, 11, 13]}
    for i, (title, header, rows, formats) in enumerate(sheets):
        ws = wb.active if i == 0 else wb.create_sheet()
        ws.title = title
        ws.append(header)
        for cell in ws[1]:
            cell.font, cell.fill = bold, fill
        for row in rows:
            ws.append(row)
            for col, f in formats.items():
                ws.cell(row=ws.max_row, column=col).number_format = f
        for col, w in enumerate(widths[title], start=1):
            ws.column_dimensions[get_column_letter(col)].width = w
        ws.freeze_panes = "A2"
        if rows:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(header))}{ws.max_row}"

    scope = next((o.title for o in rep.exam_options if o.exam_id == exam_id), None) or subject or "all-exams"
    slug = re.sub(r"[^A-Za-z0-9]+", "-", scope).strip("-").lower() or "report"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="report-{slug[:60]}.xlsx"'},
    )
