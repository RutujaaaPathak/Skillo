from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.notification import Notification

scheduler = AsyncIOScheduler()


def transition_exam_statuses():
    """Background job: scheduled -> active -> completed, submit and grade
    sessions whose time is up, mark absent students. The rules live in
    ExamService.run_status_transitions; this adds audit logs and notices."""
    from app.services.exam_service import ExamService
    from app.services.grading import backfill_grades
    from app.services.notification_service import send_exam_reminders

    db: Session = SessionLocal()
    try:
        changes = ExamService.run_status_transitions(db)
        if changes:
            for exam, old_status, new_status in changes:
                db.add(AuditLog(
                    user_id=exam.teacher_id,
                    action=f"exam_{new_status}",
                    details=f"Auto-transition: exam '{exam.title}' (id={exam.id}) changed from {old_status} to {new_status}",
                ))
                db.add(Notification(
                    user_id=exam.teacher_id,
                    title=f"Exam {new_status}: {exam.title}",
                    message=f"Your exam '{exam.title}' has automatically transitioned from '{old_status}' to '{new_status}'.",
                    category="exam",
                ))
            db.commit()
        send_exam_reminders(db)
        # Store scores for submissions made before scores were saved.
        backfill_grades(db, limit=200)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def start():
    """Add and start the background job."""
    scheduler.add_job(
        transition_exam_statuses,
        "interval",
        seconds=30,
        id="transition_exam_statuses",
        replace_existing=True,
        # Run once at startup too, so statuses are current straight away.
        next_run_time=datetime.now(timezone.utc),
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()


def shutdown():
    if scheduler.running:
        scheduler.shutdown(wait=False)
