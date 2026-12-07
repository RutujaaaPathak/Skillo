from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_teacher_or_admin
from app.database import get_db, week_label
from app.models.audit_log import AuditLog
from app.models.exam import Exam, ExamAssignment, ExamSession
from app.models.proctor_event import ProctorEvent
from app.models.user import User
from app.models.risk_report import ProctorRiskReport
from app.schemas.teacher import (
    ActivityItem,
    AnalyticsData,
    CheatedSubjectItem,
    ExamPerformanceItem,
    IntegrityTrendPoint,
    PendingEvaluationsResponse,
    PerformanceSummary,
    RecentAlertItem,
    StudentRankingItem,
    SubjectPerformanceItem,
    TeacherDashboardResponse,
    TrendData,
    WeakTopicItem,
)
from app.models.question import Question
from app.services.grading import ensure_graded, grade_session

router = APIRouter(prefix="/teacher", tags=["Teacher"])


# Submissions that count for scores: auto-graded on submit ("submitted") or
# checked by the teacher ("reviewed"). Counting only "reviewed" left every
# chart empty, because nothing on this branch sets that status.
GRADED_STATUSES = ("submitted", "reviewed")


def _graded_sessions(db: Session, assignments: list[ExamAssignment]) -> dict[int, ExamSession]:
    """Latest submitted session per assignment, with its score stored."""
    ids = [a.id for a in assignments]
    if not ids:
        return {}
    sessions = (
        db.query(ExamSession)
        .filter(ExamSession.assignment_id.in_(ids), ExamSession.status == "submitted")
        .order_by(ExamSession.id)
        .all()
    )
    latest = {sess.assignment_id: sess for sess in sessions}
    if ensure_graded(db, list(latest.values())):
        db.commit()
    return latest


def _assignment_scores(db: Session, assignments: list[ExamAssignment]) -> dict[int, float]:
    return {
        aid: sess.score_percentage
        for aid, sess in _graded_sessions(db, assignments).items()
        if sess.score_percentage is not None
    }


@router.get("/dashboard", response_model=TeacherDashboardResponse)
def get_teacher_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    active_exams = (
        db.query(Exam)
        .filter(Exam.teacher_id == current_user.id, Exam.status == "active")
        .all()
    )

    active_exam_data = []
    for exam in active_exams:
        assigned = (
            db.query(func.count(ExamAssignment.id))
            .filter(ExamAssignment.exam_id == exam.id)
            .scalar()
            or 0
        )
        started = (
            db.query(func.count(ExamAssignment.id))
            .filter(
                ExamAssignment.exam_id == exam.id,
                ExamAssignment.status.in_(["started", "submitted"]),
            )
            .scalar()
            or 0
        )
        submitted = (
            db.query(func.count(ExamAssignment.id))
            .filter(
                ExamAssignment.exam_id == exam.id,
                ExamAssignment.status == "submitted",
            )
            .scalar()
            or 0
        )
        active_exam_data.append(
            {
                "id": exam.id,
                "title": exam.title,
                "subject": exam.subject,
                "start_time": exam.start_time,
                "end_time": exam.end_time,
                "duration_minutes": exam.duration_minutes,
                "total_assigned": assigned,
                "started_count": started,
                "submitted_count": submitted,
            }
        )

    pending = (
        db.query(func.count(ExamAssignment.id))
        .join(Exam, ExamAssignment.exam_id == Exam.id)
        .filter(
            Exam.teacher_id == current_user.id,
            ExamAssignment.status == "submitted",
        )
        .scalar()
        or 0
    )

    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    alerts = (
        db.query(func.count(ProctorEvent.id), ProctorEvent.severity)
        .join(Exam, ProctorEvent.exam_id == Exam.id)
        .filter(Exam.teacher_id == current_user.id, ProctorEvent.created_at > cutoff)
        .group_by(ProctorEvent.severity)
        .all()
    )

    alert_summary = {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0}
    for count, severity in alerts:
        alert_summary["total"] += count
        if severity in alert_summary:
            alert_summary[severity] = count

    return {
        "active_exams": active_exam_data,
        "pending_evaluations": pending,
        "recent_alerts": alert_summary,
    }


@router.get("/evaluations/pending", response_model=PendingEvaluationsResponse)
def get_pending_evaluations(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    submissions = (
        db.query(ExamAssignment)
        .join(Exam, ExamAssignment.exam_id == Exam.id)
        .join(User, ExamAssignment.student_id == User.id)
        .filter(
            Exam.teacher_id == current_user.id,
            ExamAssignment.status == "submitted",
        )
        .order_by(ExamAssignment.submitted_at.desc().nulls_last(), ExamAssignment.id)
        .limit(20)
        .all()
    )

    result = []
    for s in submissions:
        result.append(
            {
                "assignment_id": s.id,
                "exam_id": s.exam_id,
                "exam_title": s.exam.title,
                "subject": s.exam.subject,
                "student_id": s.student_id,
                "student_name": s.student.name,
                "student_email": s.student.email,
                "submitted_at": s.submitted_at,
            }
        )

    return {"total": len(result), "submissions": result}


@router.get("/performance", response_model=PerformanceSummary)
def get_performance_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    teacher_exam_ids = (
        db.query(Exam.id).filter(Exam.teacher_id == current_user.id).subquery()
    )

    total_students = (
        db.query(func.count(func.distinct(ExamAssignment.student_id)))
        .filter(ExamAssignment.exam_id.in_(teacher_exam_ids))
        .scalar()
        or 0
    )

    total_submissions = (
        db.query(func.count(ExamAssignment.id))
        .filter(
            ExamAssignment.exam_id.in_(teacher_exam_ids),
            ExamAssignment.status.in_(["submitted", "reviewed"]),
        )
        .scalar()
        or 0
    )

    graded = (
        db.query(ExamAssignment)
        .filter(
            ExamAssignment.exam_id.in_(teacher_exam_ids),
            ExamAssignment.status.in_(GRADED_STATUSES),
        )
        .order_by(ExamAssignment.submitted_at.desc().nulls_last(), ExamAssignment.id)
        .limit(50)
        .all()
    )
    completed_count = sum(1 for a in graded if a.status == "reviewed")

    pending = (
        db.query(func.count(ExamAssignment.id))
        .filter(
            ExamAssignment.exam_id.in_(teacher_exam_ids),
            ExamAssignment.status == "submitted",
        )
        .scalar()
        or 0
    )

    by_assignment = _assignment_scores(db, graded)
    scores = list(by_assignment.values())
    passed = sum(1 for a in graded if a.id in by_assignment and by_assignment[a.id] / 100 * a.exam.total_marks >= a.exam.pass_mark)

    average_score = round(sum(scores) / len(scores), 2) if scores else None
    pass_rate = (
        round(passed / len(scores) * 100, 2)
        if scores
        else None
    )

    return {
        "total_students": total_students,
        "total_submissions": total_submissions,
        "completed_evaluations": completed_count,
        "pending_evaluations": pending,
        "average_score": average_score,
        "pass_rate": pass_rate,
    }


@router.get("/activities", response_model=list[ActivityItem])
def get_teacher_activities(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.user_id == current_user.id)
        .order_by(AuditLog.created_at.desc())
        .limit(15)
        .all()
    )
    return [
        {
            "id": log.id,
            "action": log.action,
            "details": log.details,
            "created_at": log.created_at,
        }
        for log in logs
    ]


@router.get("/trends", response_model=TrendData)
def get_teacher_trends(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    completed_exams = (
        db.query(Exam)
        .filter(Exam.teacher_id == current_user.id, Exam.status == "completed")
        .order_by(Exam.end_time.desc())
        .limit(10)
        .all()
    )

    performance_trend = []
    for exam in reversed(completed_exams):
        graded = (
            db.query(ExamAssignment)
            .filter(
                ExamAssignment.exam_id == exam.id,
                ExamAssignment.status.in_(GRADED_STATUSES),
            )
            .all()
        )
        scores = list(_assignment_scores(db, graded).values())
        avg = round(sum(scores) / len(scores), 1) if scores else 0
        performance_trend.append({"label": exam.title[:18], "value": avg})

    risk_counts = (
        db.query(
            ProctorRiskReport.risk_level,
            func.count(ProctorRiskReport.id),
        )
        .join(Exam, ProctorRiskReport.exam_id == Exam.id)
        .filter(Exam.teacher_id == current_user.id)
        .group_by(ProctorRiskReport.risk_level)
        .all()
    )

    risk_levels = {"clean": 0, "low": 0, "medium": 0, "high": 0, "critical": 0}
    for level, count in risk_counts:
        risk_levels[level] = count

    risk_distribution = [
        {"label": level.capitalize(), "value": count}
        for level, count in risk_levels.items()
    ]

    return {
        "performance_trend": performance_trend,
        "risk_distribution": risk_distribution,
    }


@router.get("/analytics", response_model=AnalyticsData)
def get_teacher_analytics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
    subject: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
):
    teacher_id = current_user.id

    exam_filter = [Exam.teacher_id == teacher_id]
    if subject:
        exam_filter.append(Exam.subject == subject)

    total_completed = (
        db.query(func.count(Exam.id))
        .filter(*exam_filter, Exam.status == "completed")
        .scalar()
        or 0
    )

    risk_scores = (
        db.query(ProctorRiskReport.risk_score)
        .join(Exam, ProctorRiskReport.exam_id == Exam.id)
        .filter(*exam_filter)
        .all()
    )
    avg_risk = (
        sum(r[0] for r in risk_scores) / len(risk_scores)
        if risk_scores
        else None
    )
    overall_integrity_score = (
        round(max(0, 100 - avg_risk), 1) if avg_risk is not None else None
    )

    event_filter = [
        Exam.teacher_id == teacher_id,
        ProctorEvent.severity.in_(["high", "critical"]),
    ]
    if date_from:
        event_filter.append(ProctorEvent.created_at >= datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc))
    if date_to:
        event_filter.append(ProctorEvent.created_at <= datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc))

    most_cheated = (
        db.query(
            Exam.subject,
            func.count(ProctorEvent.id),
            func.sum(case((ProctorEvent.severity == "critical", 1), else_=0)).label("critical_count"),
            func.sum(case((ProctorEvent.severity == "high", 1), else_=0)).label("high_count"),
        )
        .select_from(ProctorEvent)
        .join(Exam, ProctorEvent.exam_id == Exam.id)
        .filter(*event_filter)
        .group_by(Exam.subject)
        .order_by(func.count(ProctorEvent.id).desc())
        .first()
    )
    most_cheated_subject = (
        CheatedSubjectItem(
            subject=most_cheated[0],
            total_violations=most_cheated[1],
            critical_count=most_cheated[2],
            high_count=most_cheated[3],
        )
        if most_cheated
        else None
    )

    integrity_incidents_by_subject = {}
    rows = (
        db.query(
            Exam.subject,
            func.count(ProctorEvent.id),
        )
        .select_from(ProctorEvent)
        .join(Exam, ProctorEvent.exam_id == Exam.id)
        .filter(*event_filter)
        .group_by(Exam.subject)
        .all()
    )
    for subj, cnt in rows:
        integrity_incidents_by_subject[subj] = cnt

    all_event_filter = [Exam.teacher_id == teacher_id]
    if date_from:
        all_event_filter.append(ProctorEvent.created_at >= datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc))
    if date_to:
        all_event_filter.append(ProctorEvent.created_at <= datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc))

    weekly_raw = (
        db.query(
            week_label(ProctorEvent.created_at).label("week"),
            ProctorEvent.severity,
            func.count(ProctorEvent.id),
        )
        .select_from(ProctorEvent)
        .join(Exam, ProctorEvent.exam_id == Exam.id)
        .filter(*all_event_filter)
        .group_by("week", ProctorEvent.severity)
        .order_by("week")
        .all()
    )

    from app.services.risk_service import SEVERITY_POINTS
    weekly_map: dict[str, dict] = {}
    for week, severity, cnt in weekly_raw:
        if week not in weekly_map:
            weekly_map[week] = {"total_events": 0, "weighted_sum": 0}
        weekly_map[week]["total_events"] += cnt
        weekly_map[week]["weighted_sum"] += cnt * SEVERITY_POINTS.get(severity, 0)

    max_weight = max((d["weighted_sum"] for d in weekly_map.values()), default=1)
    integrity_trend = [
        IntegrityTrendPoint(
            week=week,
            score=round(max(0, 100 - (data["weighted_sum"] / max(1, max_weight) * 50)), 1),
            total_events=data["total_events"],
        )
        for week, data in sorted(weekly_map.items())[-12:]
    ]

    reviewed_filter = [Exam.teacher_id == teacher_id, ExamAssignment.status.in_(GRADED_STATUSES)]
    if subject:
        reviewed_filter.append(Exam.subject == subject)
    if date_from:
        reviewed_filter.append(ExamAssignment.submitted_at >= datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc))
    if date_to:
        reviewed_filter.append(ExamAssignment.submitted_at <= datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc))

    subject_scores: dict[str, list[float]] = {}
    subject_students: dict[str, set[int]] = {}
    subject_exams: dict[str, set[int]] = {}

    reviewed = (
        db.query(ExamAssignment)
        .join(Exam, ExamAssignment.exam_id == Exam.id)
        .filter(*reviewed_filter)
        .order_by(ExamAssignment.submitted_at.desc().nulls_last(), ExamAssignment.id)
        .limit(100)
        .all()
    )

    reviewed_sessions = _graded_sessions(db, reviewed)
    for assignment in reviewed:
        subj = assignment.exam.subject
        if subj not in subject_exams:
            subject_exams[subj] = set()
        subject_exams[subj].add(assignment.exam_id)
        if subj not in subject_students:
            subject_students[subj] = set()
        subject_students[subj].add(assignment.student_id)

        sess = reviewed_sessions.get(assignment.id)
        if sess is not None and sess.score_percentage is not None:
            subject_scores.setdefault(subj, []).append(sess.score_percentage)

    subject_performance = [
        SubjectPerformanceItem(
            subject=subj,
            average_score=round(sum(scores) / len(scores), 1) if scores else None,
            total_students=len(subject_students.get(subj, set())),
            total_exams=len(subject_exams.get(subj, set())),
            integrity_incidents=integrity_incidents_by_subject.get(subj, 0),
        )
        for subj, scores in sorted(subject_scores.items())
    ]

    topic_scores: dict[str, dict] = {}
    for assignment in reviewed:
        sess = reviewed_sessions.get(assignment.id)
        if sess is None:
            continue
        for g in grade_session(db, sess, assignment.exam).questions:
            if not g.answered:
                continue
            t = topic_scores.setdefault(g.topic, {
                "subject": g.subject, "total_marks": 0, "earned_marks": 0, "question_count": 0,
            })
            t["total_marks"] += g.marks
            t["question_count"] += 1
            if g.is_correct:
                t["earned_marks"] += g.marks

    weak_topics = [
        WeakTopicItem(
            topic=topic,
            subject=data["subject"],
            average_score=round(data["earned_marks"] / data["total_marks"] * 100, 1) if data["total_marks"] > 0 else 0,
            total_questions=data["question_count"],
        )
        for topic, data in sorted(topic_scores.items())
        if data["total_marks"] > 0
        and (data["earned_marks"] / data["total_marks"] * 100) < 60.0
    ]

    student_scores: dict[int, list[float]] = {}
    student_exam_count: dict[int, int] = {}
    student_latest_risk: dict[int, str] = {}

    ranking_filter = [Exam.teacher_id == teacher_id, ExamAssignment.status.in_(GRADED_STATUSES)]
    if subject:
        ranking_filter.append(Exam.subject == subject)
    if date_from:
        ranking_filter.append(ExamAssignment.submitted_at >= datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc))
    if date_to:
        ranking_filter.append(ExamAssignment.submitted_at <= datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc))

    reviewed_assignments = (
        db.query(ExamAssignment)
        .join(Exam, ExamAssignment.exam_id == Exam.id)
        .filter(*ranking_filter)
        .order_by(ExamAssignment.submitted_at.desc().nulls_last(), ExamAssignment.id)
        .limit(200)
        .all()
    )

    ranking_scores = _assignment_scores(db, reviewed_assignments)
    for assignment in reviewed_assignments:
        sid = assignment.student_id
        student_exam_count[sid] = student_exam_count.get(sid, 0) + 1
        score = ranking_scores.get(assignment.id)
        if score is not None:
            student_scores.setdefault(sid, []).append(score)

    risk_levels_for_students = (
        db.query(
            ProctorRiskReport.student_id,
            ProctorRiskReport.risk_level,
        )
        .join(Exam, ProctorRiskReport.exam_id == Exam.id)
        .filter(Exam.teacher_id == teacher_id)
        .distinct(ProctorRiskReport.student_id)
        .order_by(ProctorRiskReport.student_id, ProctorRiskReport.updated_at.desc())
        .all()
    )
    for sid, level in risk_levels_for_students:
        if sid not in student_latest_risk:
            student_latest_risk[sid] = level

    all_student_ids = set(student_scores.keys()) | set(student_exam_count.keys())
    student_ranking = []
    for sid in all_student_ids:
        scores = student_scores.get(sid, [])
        student_ranking.append(
            StudentRankingItem(
                student_id=sid,
                student_name="",
                average_score=round(sum(scores) / len(scores), 1) if scores else None,
                exams_taken=student_exam_count.get(sid, 0),
                integrity_level=student_latest_risk.get(sid),
            )
        )

    student_names_map = {}
    if all_student_ids:
        student_rows = (
            db.query(User.id, User.name)
            .filter(User.id.in_(list(all_student_ids)))
            .all()
        )
        student_names_map = {uid: name for uid, name in student_rows}

    for item in student_ranking:
        item.student_name = student_names_map.get(item.student_id, f"Student #{item.student_id}")

    student_ranking.sort(key=lambda x: (x.average_score or 0), reverse=True)

    exam_scores: dict[int, list[float]] = {}
    exam_student_count: dict[int, set[int]] = {}
    exam_info: dict[int, tuple[str, str]] = {}

    for assignment in reviewed_assignments:
        eid = assignment.exam_id
        sid = assignment.student_id
        exam_student_count.setdefault(eid, set()).add(sid)
        if eid not in exam_info:
            exam_info[eid] = (assignment.exam.title, assignment.exam.subject)
        score = ranking_scores.get(assignment.id)
        if score is not None:
            exam_scores.setdefault(eid, []).append(score)

    exam_performance = [
        ExamPerformanceItem(
            exam_id=eid,
            title=exam_info[eid][0],
            subject=exam_info[eid][1],
            average_score=round(sum(scores) / len(scores), 1) if scores else None,
            student_count=len(exam_student_count.get(eid, set())),
        )
        for eid, scores in sorted(exam_scores.items(), key=lambda x: sum(x[1]) / len(x[1]) if x[1] else 0, reverse=True)
    ]

    return {
        "total_exams_completed": total_completed,
        "overall_integrity_score": overall_integrity_score,
        "most_cheated_subject": most_cheated_subject,
        "weak_topics": weak_topics,
        "subject_performance": subject_performance,
        "integrity_trend": integrity_trend,
        "student_ranking": student_ranking[:50],
        "exam_performance": exam_performance,
    }


@router.get("/alerts/recent", response_model=list[RecentAlertItem])
def get_recent_alerts(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    events = (
        db.query(ProctorEvent)
        .join(Exam, ProctorEvent.exam_id == Exam.id)
        .join(User, ProctorEvent.student_id == User.id)
        .filter(Exam.teacher_id == current_user.id)
        .order_by(ProctorEvent.created_at.desc())
        .limit(10)
        .all()
    )
    return [
        {
            "id": e.id,
            "exam_id": e.exam_id,
            "exam_title": e.exam.title,
            "student_id": e.student_id,
            "student_name": e.student.name,
            "event_type": e.event_type,
            "severity": e.severity,
            "description": e.description,
            "created_at": e.created_at,
        }
        for e in events
    ]


@router.get("/subjects", response_model=list[str])
def get_teacher_subjects(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    seen = set()
    result = []

    if current_user.subjects:
        for s in current_user.subjects.split(","):
            s = s.strip()
            if s and s not in seen:
                seen.add(s)
                result.append(s)

    exam_subjects = (
        db.query(Exam.subject)
        .filter(Exam.teacher_id == current_user.id)
        .distinct()
        .all()
    )
    for (s,) in exam_subjects:
        if s and s not in seen:
            seen.add(s)
            result.append(s)

    question_subjects = (
        db.query(Question.subject)
        .filter(Question.teacher_id == current_user.id)
        .distinct()
        .all()
    )
    for (s,) in question_subjects:
        if s and s not in seen:
            seen.add(s)
            result.append(s)

    if current_user.branch:
        dept_question_subjects = (
            db.query(Question.subject)
            .join(User, Question.teacher_id == User.id)
            .filter(User.branch == current_user.branch)
            .distinct()
            .all()
        )
        for (s,) in dept_question_subjects:
            if s and s not in seen:
                seen.add(s)
                result.append(s)

    return sorted(result)
