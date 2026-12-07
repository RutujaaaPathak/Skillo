"""What an admin needs to see today: exams, who is writing, alerts and
teachers waiting to be let in. Reading it changes nothing.

The students of one exam come from the teacher's live room
(GET /teacher/live/exams/{id}), which an admin may also open."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import require_admin
from app.database import get_db
from app.models.exam import Exam, ExamQuestion
from app.models.proctor_event import ProctorEvent
from app.models.user import User
from app.routes.live import LiveExam, _live_exam, _naive, _now
from app.services.auth_service import AuthService
from app.services.exam_service import ExamService

router = APIRouter(prefix="/admin", tags=["Admin"])

SHOWN_ALERTS = 20
SHOWN_NEXT = 5


class DashboardExam(LiveExam):
    teacher: str
    teacher_email: str
    institution: str | None = None
    questions: int
    alerts: int


def _alerts(db: Session, start: datetime, end: datetime) -> list[dict]:
    """Serious alerts of the day, one line per student and exam. Alerts a
    teacher marked as a false alarm are left out."""
    rows = (
        db.query(ProctorEvent.exam_id, ProctorEvent.student_id, ProctorEvent.event_type,
                 func.count(), func.max(ProctorEvent.created_at))
        .filter(ProctorEvent.severity.in_(["high", "critical"]), ProctorEvent.dismissed_at.is_(None),
                ProctorEvent.created_at >= start, ProctorEvent.created_at < end)
        .group_by(ProctorEvent.exam_id, ProctorEvent.student_id, ProctorEvent.event_type)
        .all()
    )
    grouped: dict[tuple[int, int], dict] = {}
    for exam_id, student_id, kind, n, last in rows:
        g = grouped.setdefault((exam_id, student_id), {"exam_id": exam_id, "student_id": student_id, "count": 0, "kinds": {}, "last_at": last})
        g["count"] += n
        g["kinds"][kind] = n
        g["last_at"] = max(g["last_at"], last)
    return sorted(grouped.values(), key=lambda g: g["last_at"], reverse=True)


@router.get("/dashboard")
def dashboard(
    start: datetime = Query(..., description="When the admin's day starts"),
    end: datetime = Query(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    # Only the browser knows when the admin's day begins.
    start, end = _naive(start), _naive(end)
    if not timedelta(0) < end - start <= timedelta(hours=26):
        raise HTTPException(status_code=400, detail="Ask for one day")

    alerts = _alerts(db, start, end)
    planned = db.query(Exam).filter(Exam.status.in_(["scheduled", "active", "completed"]))
    # The two days cover grace and extra time; window_end is exact.
    today = [e for e in planned.filter(Exam.start_time < end, Exam.end_time > start - timedelta(days=2))
             if ExamService.window_end(e) > start]
    ids = [e.id for e in today]
    questions = dict(db.query(ExamQuestion.exam_id, func.count()).filter(ExamQuestion.exam_id.in_(ids)).group_by(ExamQuestion.exam_id).all())
    rank = {"active": 0, "scheduled": 1, "completed": 2}
    exams = [
        DashboardExam(
            **_live_exam(db, e).model_dump(),
            teacher=e.teacher.name, teacher_email=e.teacher.email, institution=e.teacher.college,
            questions=questions.get(e.id, 0), alerts=sum(a["count"] for a in alerts if a["exam_id"] == e.id),
        )
        for e in sorted(today, key=lambda e: (rank[e.status], e.start_time, e.id))
    ]

    shown = alerts[:SHOWN_ALERTS]
    names = dict(db.query(User.id, User.name).filter(User.id.in_({a["student_id"] for a in shown})).all())
    titles = dict(db.query(Exam.id, Exam.title).filter(Exam.id.in_({a["exam_id"] for a in shown})).all())
    waiting = AuthService.admin_list_users(db, status_filter="waiting", limit=5)
    coming = planned.filter(Exam.start_time >= end, Exam.status == "scheduled").order_by(Exam.start_time, Exam.id)
    return {
        "exams": exams,
        "writing": sum(e.writing for e in exams),
        "alerts": [{**a, "student": names.get(a["student_id"]), "exam": titles.get(a["exam_id"])} for a in shown],
        "students_with_alerts": len({a["student_id"] for a in alerts}),
        "waiting": {"total": waiting["total"], "names": [u["name"] for u in waiting["users"]]},
        "next_exams": [{"id": e.id, "title": e.title, "teacher": e.teacher.name, "start_time": e.start_time} for e in coming.limit(SHOWN_NEXT)],
        "server_time": _now(),
    }
