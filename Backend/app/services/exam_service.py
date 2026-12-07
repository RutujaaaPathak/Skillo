import json
import random
import secrets
from datetime import datetime, timedelta, timezone

# pyrefly: ignore [missing-import]
from fastapi import HTTPException, status
# pyrefly: ignore [missing-import]
from sqlalchemy import func as sa_func
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.exam import Exam, ExamAssignment, ExamQuestion, ExamSession, StudentAnswer
from app.models.exam_rules import ExamRules
from app.models.question import Question
from app.models.user import User
from app.core.config import settings
from app.services import notification_service as notices
from app.services.audit_service import AuditService
from app.services.proctor_service import ProctorService
from app.services.grading import ensure_graded, grade_session, store_grade
from app.services.risk_service import integrity_from_risk
from app.schemas.exam import AnswerSyncRequest, ExamCreate, ExamQuestionBulkCreate, ExamRescheduleRequest, ExamRulesBody, ExamUpdate


# How long a passed pre-exam security check stays valid for starting an exam.
PRE_EXAM_CHECK_VALIDITY = timedelta(hours=3)
# Where late entry is not allowed, a student who passed the security check
# before the start still needs a moment to open the paper once it opens.
CHECKED_IN_LEEWAY = timedelta(minutes=5)
# Extra time after a student's deadline for the browser's final sync to
# reach the server (network latency, a slow auto-submit).
SYNC_ALLOWANCE = timedelta(minutes=2)


def _to_utc_naive(dt: datetime | None) -> datetime | None:
    """Normalise a datetime to naive UTC.

    The database stores naive UTC datetimes, while request bodies may carry
    timezone-aware values. Comparing the two raises TypeError, so every
    comparison goes through this helper.
    """
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ExamService:
    @staticmethod
    def _log_audit(db: Session, user_id: int, action: str, details: str | None = None):
        db.add(AuditLog(user_id=user_id, action=action, details=details))
        db.flush()

    @staticmethod
    def window_end(exam: Exam) -> datetime:
        """When the exam closes for everyone: end + grace + any time the
        teacher added during the exam, or when the teacher ended it early."""
        end = _to_utc_naive(exam.end_time) + timedelta(minutes=(exam.grace_period_minutes or 0) + (exam.extra_minutes or 0))
        return min(end, _to_utc_naive(exam.ended_at)) if exam.ended_at else end

    @staticmethod
    def session_deadline(session: ExamSession, exam: Exam) -> datetime:
        """When this student's time is up: their own duration from when the
        exam opened for them, capped by the exam window (end + grace). Extra
        time (for everyone, or for this student) moves both; ending the exam
        early stops everyone at that moment."""
        personal_start = max(_to_utc_naive(session.downloaded_at), _to_utc_naive(exam.start_time))
        own_extra = (session.assignment.extra_minutes or 0) if session.assignment else 0
        extra = timedelta(minutes=(exam.extra_minutes or 0) + own_extra)
        window_end = _to_utc_naive(exam.end_time) + timedelta(minutes=exam.grace_period_minutes or 0) + extra
        deadline = min(personal_start + timedelta(minutes=exam.duration_minutes) + extra, window_end)
        return min(deadline, _to_utc_naive(exam.ended_at)) if exam.ended_at else deadline

    @staticmethod
    def _close_session(db: Session, session: ExamSession, now: datetime) -> None:
        session.status = "submitted"
        session.submitted_at = now
        session.assignment.status = "submitted"
        session.assignment.submitted_at = now
        db.flush()
        store_grade(session, grade_session(db, session))

    @staticmethod
    def run_status_transitions(db: Session) -> list[tuple[Exam, str, str]]:
        """Advance exam and session states. Runs from the background scheduler
        (every 30 seconds), not on every request. Returns the exam changes."""
        now = _utcnow_naive()
        changes: list[tuple[Exam, str, str]] = []

        for exam in db.query(Exam).filter(Exam.status == "scheduled").all():
            if _to_utc_naive(exam.start_time) <= now:
                exam.status = "active"
                changes.append((exam, "scheduled", "active"))

        for exam in db.query(Exam).filter(Exam.status == "active").all():
            if ExamService.window_end(exam) <= now:
                exam.status = "completed"
                changes.append((exam, "active", "completed"))

        # Submit (and grade) open sessions whose time is up: at the exam end,
        # or earlier when the student's own duration has run out. The
        # allowance gives a last sync from the browser time to arrive.
        open_sessions = (
            db.query(ExamSession)
            .filter(ExamSession.status.in_(["downloaded", "started"]))
            .all()
        )
        for s in open_sessions:
            if ExamService.session_deadline(s, s.exam) + SYNC_ALLOWANCE <= now:
                ExamService._close_session(db, s, now)

        # Students who never opened a completed exam are absent, not
        # "submitted" (which counted them as sitting it with zero).
        completed_ids = db.query(Exam.id).filter(Exam.status == "completed")
        db.query(ExamAssignment).filter(
            ExamAssignment.status == "assigned",
            ExamAssignment.exam_id.in_(completed_ids),
        ).update({ExamAssignment.status: "absent"}, synchronize_session=False)
        # Repair rows the old rule marked "submitted" without any attempt.
        db.query(ExamAssignment).filter(
            ExamAssignment.status == "submitted",
            ~ExamAssignment.id.in_(db.query(ExamSession.assignment_id)),
        ).update({ExamAssignment.status: "absent", ExamAssignment.submitted_at: None}, synchronize_session=False)

        db.commit()
        return changes

    @staticmethod
    def _refresh_exam_status(db: Session, exam: Exam) -> None:
        """Bring one exam's status up to date between scheduler runs, for the
        requests where it matters (opening and syncing an exam)."""
        now = _utcnow_naive()
        changed = False
        if exam.status == "scheduled" and _to_utc_naive(exam.start_time) <= now:
            exam.status = "active"
            changed = True
        if exam.status == "active" and ExamService.window_end(exam) <= now:
            exam.status = "completed"
            changed = True
        if changed:
            db.commit()

    @staticmethod
    def _submitted_session(db: Session, assignment_id: int) -> ExamSession | None:
        """The graded attempt for an assignment, with its score stored."""
        session = (
            db.query(ExamSession)
            .filter(ExamSession.assignment_id == assignment_id, ExamSession.status == "submitted")
            .order_by(ExamSession.submitted_at.desc().nulls_last(), ExamSession.id.desc())
            .first()
        )
        if session and ensure_graded(db, [session]):
            db.commit()
        return session

    @staticmethod
    def get_rules(db: Session) -> ExamRulesBody:
        row = db.get(ExamRules, 1)
        return ExamRulesBody.model_validate(row) if row else ExamRulesBody()

    @staticmethod
    def set_rules(db: Session, admin: User, rules: ExamRulesBody) -> ExamRulesBody:
        before = ExamService.get_rules(db).model_dump()
        changes = {k: v for k, v in rules.model_dump().items() if v != before[k]}
        if changes:
            db.merge(ExamRules(id=1, **rules.model_dump()))
            db.commit()
            AuditService.log("admin_exam_rules_updated", user_id=admin.id, details=changes)
        return rules

    @staticmethod
    def create(db: Session, data: ExamCreate, teacher: User) -> Exam:
        if data.end_time <= data.start_time:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="end_time must be after start_time")
        existing = db.query(Exam).filter(Exam.teacher_id == teacher.id, Exam.title == data.title).first()
        if existing:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"An exam with the title '{data.title}' already exists")
        if data.status == "scheduled" and _to_utc_naive(data.start_time) <= _utcnow_naive():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot schedule an exam with a past start time")
        if data.grace_period_minutes < 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="grace_period_minutes cannot be negative")
        if data.late_entry_cutoff_minutes < 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="late_entry_cutoff_minutes cannot be negative")
        # Every setting the teacher chose. Listing fields by hand had left out
        # fullscreen, microphone, monitoring, shuffling and negative marking,
        # so those always kept their defaults.
        exam = Exam(teacher_id=teacher.id, pass_percent=ExamService.get_rules(db).pass_percent, **data.model_dump())
        db.add(exam)
        db.flush()
        ExamService._log_audit(db, teacher.id, "exam_created", f"Created exam '{data.title}' (id={exam.id})")
        db.commit()
        db.refresh(exam)
        return exam

    @staticmethod
    def get_all(db: Session, user: User) -> list[Exam]:
        q = db.query(Exam)
        if user.role == "teacher":
            q = q.filter(Exam.teacher_id == user.id)
        return q.order_by(Exam.created_at.desc()).all()

    @staticmethod
    def get_by_id(db: Session, exam_id: int, user: User) -> Exam:
        exam = db.query(Exam).filter(Exam.id == exam_id).first()
        if not exam:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
        if user.role == "admin":
            return exam
        if user.role == "teacher":
            if exam.teacher_id != user.id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this exam")
            return exam
        # Student — check if assigned
        assignment = (
            db.query(ExamAssignment)
            .filter(
                ExamAssignment.exam_id == exam_id,
                ExamAssignment.student_id == user.id,
            )
            .first()
        )
        if not assignment:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You are not assigned to this exam")
        return exam

    # Changes allowed once any student has opened the exam: they do not
    # change the paper or the rules a student is already working under.
    SAFE_AFTER_START = frozenset({"title", "description", "end_time", "grace_period_minutes"})
    DATETIME_FIELDS = frozenset({"start_time", "end_time", "original_start_time"})

    @staticmethod
    def started_count(db: Session, exam_id: int) -> int:
        """Students who have opened (downloaded) the exam."""
        return (
            db.query(ExamSession.student_id)
            .filter(ExamSession.exam_id == exam_id)
            .distinct()
            .count()
        )

    @staticmethod
    def edit_info(db: Session, exam_id: int, user: User) -> dict:
        exam = ExamService.get_by_id(db, exam_id, user)
        started = ExamService.started_count(db, exam.id)
        if exam.status in ("completed", "cancelled"):
            mode, message = "none", f"This exam is {exam.status}, so it can no longer be edited."
        elif started:
            mode = "limited"
            message = (
                f"{started} student{'s have' if started != 1 else ' has'} already opened this exam. "
                "To keep it fair you can only change the title, the description, and give more time "
                "(a later closing time or a longer grace period)."
            )
        else:
            mode, message = "all", None
        return {
            "exam_id": exam.id,
            "status": exam.status,
            "mode": mode,
            "started_count": started,
            "safe_fields": sorted(ExamService.SAFE_AFTER_START),
            "message": message,
        }

    @staticmethod
    def update(db: Session, exam_id: int, data: ExamUpdate, user: User) -> Exam:
        exam = ExamService.get_by_id(db, exam_id, user)

        if exam.status in ("completed", "cancelled"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot modify a {exam.status} exam")

        # Only fields whose value really changes count: the edit form sends
        # every field, most of them unchanged.
        changes = {}
        for field, value in data.model_dump(exclude_unset=True).items():
            if field in ExamService.DATETIME_FIELDS:
                value = _to_utc_naive(value)
                current = _to_utc_naive(getattr(exam, field))
            else:
                current = getattr(exam, field)
            if value != current:
                changes[field] = value
        if not changes:
            return exam

        started = ExamService.started_count(db, exam.id)
        if started:
            blocked = sorted(f for f in changes if f not in ExamService.SAFE_AFTER_START)
            if blocked:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Students have already opened this exam, so only the title, description, closing time "
                        f"and grace period can change. Not saved: {', '.join(blocked)}."
                    ),
                )
            if "end_time" in changes and changes["end_time"] < _to_utc_naive(exam.end_time):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail="Students have started, so the closing time can only move later.")
            if "grace_period_minutes" in changes and changes["grace_period_minutes"] < (exam.grace_period_minutes or 0):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail="Students have started, so the grace period can only get longer.")

        if "title" in changes:
            title = (changes["title"] or "").strip()
            if not title:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Title cannot be empty")
            changes["title"] = title
            conflict = db.query(Exam).filter(Exam.teacher_id == exam.teacher_id, Exam.title == title, Exam.id != exam.id).first()
            if conflict:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"An exam with the title '{title}' already exists")

        if (changes.get("duration_minutes") or 1) < 1:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Duration must be at least 1 minute")
        if (changes.get("tab_switch_limit") or 0) < 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tab switch limit cannot be negative")
        for f in ("grace_period_minutes", "late_entry_cutoff_minutes", "negative_marks_per_question"):
            if (changes.get(f) or 0) < 0:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{f.replace('_', ' ').capitalize()} cannot be negative")
        total = changes.get("total_marks", exam.total_marks)
        passing = changes.get("passing_marks", exam.passing_marks)
        if passing is not None and (passing < 0 or passing > total):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Passing marks must be between 0 and the total marks")

        new_status = changes.get("status", exam.status)
        if "status" in changes:
            valid_transitions = {
                "draft": {"scheduled"},
                "scheduled": {"draft"},
                "active": {"completed"},
            }
            if new_status not in valid_transitions.get(exam.status, set()):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cannot transition status from '{exam.status}' to '{new_status}'"
                )
            if new_status == "scheduled":
                question_count = db.query(ExamQuestion).filter(ExamQuestion.exam_id == exam.id).count()
                if question_count == 0:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Cannot publish an exam with no questions. Add at least one question first."
                    )

        start = changes.get("start_time", _to_utc_naive(exam.start_time))
        end = changes.get("end_time", _to_utc_naive(exam.end_time))
        if end <= start:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="end_time must be after start_time")
        now = _utcnow_naive()
        if "start_time" in changes and new_status == "scheduled" and start <= now:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The start time must be in the future")

        was_draft = exam.status == "draft"
        for field, value in changes.items():
            setattr(exam, field, value)
        # Moving an open exam's start into the future closes it again until then.
        if exam.status == "active" and not started and start > now:
            exam.status = "scheduled"
        ExamService._log_audit(db, user.id, "exam_updated",
                               f"Edited exam '{exam.title}' (id={exam.id}): {', '.join(sorted(changes))}")
        if exam.status == "draft":
            notices.clear(db, exam.id)  # taken back: students no longer see it
        elif was_draft:
            notices.exam_assigned(db, exam)
        elif "start_time" in changes:
            notices.exam_rescheduled(db, exam)
        db.commit()
        db.refresh(exam)
        return exam

    @staticmethod
    def replace_questions(db: Session, exam_id: int, data: ExamQuestionBulkCreate, user: User) -> list[ExamQuestion]:
        """Set the exam's question list (which questions, their marks and
        order) in one go. Only before any student has opened the exam."""
        exam = ExamService.get_by_id(db, exam_id, user)
        if exam.status in ("completed", "cancelled"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot modify questions on a {exam.status} exam")
        if ExamService.started_count(db, exam.id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Students have already opened this exam, so its questions can no longer change.",
            )
        ids = [q.question_id for q in data.questions]
        if len(ids) != len(set(ids)):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A question appears twice")
        if any(q.marks < 1 for q in data.questions):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Each question needs at least 1 mark")
        if not ids and exam.status != "draft":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="A published exam needs at least one question")
        owned = db.query(Question.id).filter(Question.id.in_(ids or [0]))
        if user.role != "admin":
            owned = owned.filter(Question.teacher_id == exam.teacher_id)
        found = {qid for (qid,) in owned.all()}
        missing = [qid for qid in ids if qid not in found]
        if missing:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"Questions not found in your bank: {', '.join(map(str, missing))}")

        db.query(ExamQuestion).filter(ExamQuestion.exam_id == exam.id).delete(synchronize_session=False)
        links = [
            ExamQuestion(exam_id=exam.id, question_id=q.question_id, marks=q.marks, order_index=i)
            for i, q in enumerate(data.questions)
        ]
        db.add_all(links)
        ExamService._log_audit(db, user.id, "exam_questions_updated",
                               f"Set {len(links)} questions on exam '{exam.title}' (id={exam.id})")
        db.commit()
        for link in links:
            db.refresh(link)
        return links

    @staticmethod
    def delete(db: Session, exam_id: int, user: User) -> None:
        exam = ExamService.get_by_id(db, exam_id, user)
        # Deleting would erase students' answers and results with it.
        attempted = db.query(ExamSession.id).filter(ExamSession.exam_id == exam.id).first()
        if attempted:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Students have already attempted this exam, so it cannot be deleted. Cancel it instead.",
            )
        notices.clear(db, exam.id)
        db.delete(exam)
        db.commit()

    @staticmethod
    def cancel(db: Session, exam_id: int, reason: str, user: User) -> Exam:
        exam = ExamService.get_by_id(db, exam_id, user)
        if exam.status == "cancelled":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Exam is already cancelled")
        if exam.status == "completed":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot cancel a completed exam")
        exam.status = "cancelled"
        exam.cancellation_reason = reason
        ExamService._log_audit(db, user.id, "exam_cancelled", f"Cancelled exam '{exam.title}' (id={exam.id}): {reason}")
        notices.exam_cancelled(db, exam, reason)
        db.commit()
        db.refresh(exam)
        return exam

    @staticmethod
    def reschedule(db: Session, exam_id: int, data: ExamRescheduleRequest, user: User) -> Exam:
        exam = ExamService.get_by_id(db, exam_id, user)
        if exam.status != "scheduled":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot reschedule an exam with status '{exam.status}'. Only scheduled exams can be rescheduled."
            )
        if _to_utc_naive(data.new_start_time) <= _utcnow_naive():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New start time must be in the future")
        if exam.original_start_time is None:
            exam.original_start_time = exam.start_time
        old_start = exam.start_time
        exam.start_time = data.new_start_time
        exam.end_time = data.new_end_time
        exam.reschedule_reason = data.reason
        ExamService._log_audit(
            db, user.id, "exam_rescheduled",
            f"Rescheduled exam '{exam.title}' (id={exam.id}): old_start={old_start.isoformat()}, new_start={data.new_start_time.isoformat()}, reason={data.reason}"
        )
        notices.exam_rescheduled(db, exam, data.reason)
        db.commit()
        db.refresh(exam)
        return exam

    @staticmethod
    def _find_conflicts(
        db: Session,
        teacher_id: int,
        start_time: datetime,
        end_time: datetime,
        exclude_exam_id: int | None = None,
    ) -> list[Exam]:
        query = db.query(Exam).filter(
            Exam.teacher_id == teacher_id,
            Exam.status.in_(["scheduled", "active"]),
            Exam.start_time < end_time,
            Exam.end_time > start_time,
        )
        if exclude_exam_id is not None:
            query = query.filter(Exam.id != exclude_exam_id)
        return query.order_by(Exam.start_time).all()

    @staticmethod
    def check_conflicts(
        db: Session,
        teacher_id: int,
        start_time: datetime,
        end_time: datetime,
        exclude_exam_id: int | None = None,
    ) -> dict:
        conflicting = ExamService._find_conflicts(db, teacher_id, start_time, end_time, exclude_exam_id)
        return {
            "has_conflict": len(conflicting) > 0,
            "conflicts": conflicting,
        }

    @staticmethod
    def check_student_conflicts(
        db: Session, student_id: int, start_time: datetime, end_time: datetime
    ) -> list[dict]:
        assignments = db.query(ExamAssignment).filter(
            ExamAssignment.student_id == student_id,
        ).all()
        conflicts = []
        start_time = _to_utc_naive(start_time)
        end_time = _to_utc_naive(end_time)
        for a in assignments:
            e = a.exam
            if e.status not in ("scheduled", "active"):
                continue
            if _to_utc_naive(e.start_time) < end_time and _to_utc_naive(e.end_time) > start_time:
                conflicts.append({
                    "student_id": student_id,
                    "exam_id": e.id,
                    "exam_title": e.title,
                    "exam_start_time": e.start_time,
                    "exam_end_time": e.end_time,
                })
        return conflicts

    @staticmethod
    def add_questions(db: Session, exam_id: int, data: ExamQuestionBulkCreate, user: User) -> list[ExamQuestion]:
        exam = ExamService.get_by_id(db, exam_id, user)
        if exam.status in ("completed", "cancelled"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot modify questions on a {exam.status} exam")
        if ExamService.started_count(db, exam.id):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="Students have already opened this exam, so its questions can no longer change.")
        existing = {eq.question_id for eq in db.query(ExamQuestion).filter(ExamQuestion.exam_id == exam_id).all()}
        links = []
        for q in data.questions:
            if q.question_id in existing:
                continue
            link = ExamQuestion(exam_id=exam_id, question_id=q.question_id, marks=q.marks, order_index=q.order_index)
            db.add(link)
            links.append(link)
        db.commit()
        for link in links:
            db.refresh(link)
        return links

    @staticmethod
    def get_questions(db: Session, exam_id: int, user: User) -> list[ExamQuestion]:
        ExamService.get_by_id(db, exam_id, user)
        return (
            db.query(ExamQuestion)
            .filter(ExamQuestion.exam_id == exam_id)
            .order_by(ExamQuestion.order_index)
            .all()
        )

    @staticmethod
    def assign_students(db: Session, exam_id: int, student_ids: list[int], user: User) -> list[ExamAssignment]:
        exam = ExamService.get_by_id(db, exam_id, user)
        # Teachers may only assign students from their own institution;
        # otherwise any student ID on the platform could be pulled in.
        if user.role == "teacher":
            allowed_ids = {
                uid for (uid,) in db.query(User.id).filter(
                    User.id.in_(student_ids),
                    User.role == "student",
                    User.institution_id == user.institution_id,
                    User.institution_id.isnot(None),
                ).all()
            }
            outside = [sid for sid in student_ids if sid not in allowed_ids]
            if outside:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can only assign students from your own institution.",
                )
        assignments = ExamService.add_assignments(db, exam, student_ids, user.id)
        db.commit()
        for a in assignments:
            db.refresh(a)
        return assignments

    @staticmethod
    def clashing_students(db: Session, exam: Exam, student_ids: list[int]) -> list[int]:
        """Those with another exam during this one."""
        return [
            sid for sid in student_ids
            if any(c["exam_id"] != exam.id for c in ExamService.check_student_conflicts(db, sid, exam.start_time, exam.end_time))
        ]

    @staticmethod
    def add_assignments(db: Session, exam: Exam, student_ids: list[int], assigned_by: int) -> list[ExamAssignment]:
        """Give the exam to the students who do not have it yet and tell them.
        Refuses the whole list if one of them has another exam then. Who may be
        assigned is the caller's check, and so is the commit."""
        if exam.status in ("draft", "completed", "cancelled"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot assign students to a {exam.status} exam")
        # A student who already has this exam is no clash and needs nothing.
        have = {sid for (sid,) in db.query(ExamAssignment.student_id).filter(
            ExamAssignment.exam_id == exam.id, ExamAssignment.student_id.in_(student_ids)).all()}
        students = db.query(User).filter(User.id.in_(set(student_ids) - have), User.role == "student").order_by(User.id).all()
        clashing = set(ExamService.clashing_students(db, exam, [s.id for s in students]))
        if clashing:
            names = ", ".join(s.name for s in students if s.id in clashing)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot assign. The following students already have an exam during this time slot: {names}"
            )
        assignments = [ExamAssignment(exam_id=exam.id, student_id=s.id, assigned_by=assigned_by) for s in students]
        db.add_all(assignments)
        db.flush()
        notices.exam_assigned(db, exam, [a.student_id for a in assignments])
        return assignments

    @staticmethod
    def get_assigned_students(db: Session, exam_id: int, user: User) -> list[ExamAssignment]:
        ExamService.get_by_id(db, exam_id, user)
        return db.query(ExamAssignment).filter(ExamAssignment.exam_id == exam_id).order_by(ExamAssignment.assigned_at.desc()).all()

    @staticmethod
    def remove_assignment(db: Session, assignment_id: int, user: User) -> None:
        assignment = db.query(ExamAssignment).filter(ExamAssignment.id == assignment_id).first()
        if not assignment:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
        exam = db.query(Exam).filter(Exam.id == assignment.exam_id).first()
        if not exam:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
        if exam.teacher_id != user.id and user.role != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
        attempted = db.query(ExamSession.id).filter(ExamSession.assignment_id == assignment.id).first()
        if attempted:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This student has already started the exam, so the assignment cannot be removed.",
            )
        notices.clear(db, exam.id, student_id=assignment.student_id)
        db.delete(assignment)
        db.commit()

    @staticmethod
    def get_my_exams(db: Session, user: User) -> list[ExamAssignment]:
        return (
            db.query(ExamAssignment)
            .filter(ExamAssignment.student_id == user.id)
            .order_by(ExamAssignment.assigned_at.desc())
            .all()
        )

    @staticmethod
    def _graded_attempts(db: Session, student_ids: list[int] | None = None, user: User | None = None):
        """(assignment, submitted session) pairs with scores stored, newest
        first, one per assignment. Loads everything in one query."""
        q = (
            db.query(ExamAssignment, ExamSession)
            .join(ExamSession, ExamSession.assignment_id == ExamAssignment.id)
            .filter(
                ExamAssignment.status.in_(["submitted", "reviewed"]),
                ExamSession.status == "submitted",
            )
        )
        if user is not None:
            q = q.filter(ExamAssignment.student_id == user.id)
        elif student_ids is not None:
            q = q.filter(ExamAssignment.student_id.in_(student_ids))
        rows = q.order_by(ExamAssignment.submitted_at.desc().nulls_last(), ExamSession.id.desc()).all()
        seen: set[int] = set()
        attempts = []
        for a, sess in rows:
            if a.id in seen:
                continue
            seen.add(a.id)
            attempts.append((a, sess))
        if ensure_graded(db, [sess for _, sess in attempts]):
            db.commit()
        # A student never sees (or is measured on) a result the teacher has
        # not published yet.
        return [(a, sess) for a, sess in attempts if a.exam is None or a.exam.results_visible]

    @staticmethod
    def get_my_exam_overview(db: Session, user: User) -> list[dict]:
        """Every exam assigned to the student with where it stands for them:
        upcoming, open, in_progress (still writing), submitted, missed or
        cancelled, plus the result once the teacher has released it."""
        now = _utcnow_naive()
        assignments = (
            db.query(ExamAssignment)
            .join(Exam, Exam.id == ExamAssignment.exam_id)
            .filter(ExamAssignment.student_id == user.id, Exam.status != "draft")
            .all()
        )
        if not assignments:
            return []
        exam_ids = [a.exam_id for a in assignments]
        sessions: dict[int, ExamSession] = {}
        for sess in (
            db.query(ExamSession)
            .filter(ExamSession.student_id == user.id, ExamSession.exam_id.in_(exam_ids))
            .order_by(ExamSession.id)
            .all()
        ):
            prev = sessions.get(sess.assignment_id)
            # A submitted attempt wins over an open one; otherwise the newest.
            if prev is None or prev.status != "submitted" or sess.status == "submitted":
                sessions[sess.assignment_id] = sess
        submitted = [sess for sess in sessions.values() if sess.status == "submitted"]
        if submitted and ensure_graded(db, submitted):
            db.commit()
        question_counts = dict(
            db.query(ExamQuestion.exam_id, sa_func.count(ExamQuestion.id))
            .filter(ExamQuestion.exam_id.in_(exam_ids))
            .group_by(ExamQuestion.exam_id)
            .all()
        )

        items = []
        for a in assignments:
            exam = a.exam
            sess = sessions.get(a.id)
            start = _to_utc_naive(exam.start_time)
            closes = ExamService.window_end(exam)
            if exam.allow_late_entry is False:
                start_by = start
            elif exam.late_entry_cutoff_minutes:
                start_by = start + timedelta(minutes=exam.late_entry_cutoff_minutes)
            else:
                start_by = None
            deadline = ExamService.session_deadline(sess, exam) if sess and sess.status != "submitted" else None

            if exam.status == "cancelled":
                state = "cancelled"
            elif a.status in ("submitted", "reviewed") or (sess and sess.status == "submitted"):
                state = "submitted"
            elif sess and deadline is not None:
                # Opened but not submitted: writing until their time is up,
                # then the scheduler submits what was saved.
                state = "in_progress" if deadline > now else "submitted"
            elif a.status == "absent" or exam.status == "completed" or closes <= now:
                state = "missed"
            elif exam.status == "active" or start <= now:
                # Past the latest start time the teacher allowed.
                too_late = start_by is not None and now > start_by
                if too_late and exam.allow_late_entry is False:
                    too_late = not ExamService._checked_in_on_time(db, exam, user.id, now)
                state = "missed" if too_late else "open"
            else:
                state = "upcoming"

            result = None
            if state == "submitted":
                graded = sess if sess and sess.status == "submitted" else None
                result = {"released": bool(exam.results_visible)}
                if exam.results_visible and graded is not None:
                    total = graded.total_marks if graded.total_marks is not None else float(exam.total_marks or 0)
                    pass_mark = exam.pass_mark
                    earned = graded.earned_marks
                    if earned is None and graded.score_percentage is not None:
                        earned = round(graded.score_percentage / 100.0 * total, 2)
                    result.update({
                        "score_percentage": graded.score_percentage,
                        "earned_marks": earned,
                        "total_marks": total,
                        "correct_count": graded.correct_count,
                        "pending_review_count": graded.pending_review_count or 0,
                        "passed": None if graded.score_percentage is None
                        else (graded.score_percentage / 100.0) * (exam.total_marks or 0) >= pass_mark,
                    })

            items.append({
                "exam_id": exam.id,
                "title": exam.title,
                "subject": exam.subject,
                "teacher_name": exam.teacher.name if exam.teacher else None,
                "total_marks": exam.total_marks,
                "duration_minutes": exam.duration_minutes,
                "total_questions": question_counts.get(exam.id, 0),
                "start_time": start,
                "closes_at": closes,
                "start_by": start_by,
                "exam_status": exam.status,
                "state": state,
                # Counted by the server, so a wrong clock on the student's
                # device does not give a wrong countdown.
                "opens_in_seconds": max(0, int((start - now).total_seconds())) if state == "upcoming" else None,
                "needs": [name for name, on in (
                    ("camera", exam.camera_required),
                    ("microphone", exam.microphone_required),
                    ("voice", exam.voice_verification_enabled),
                    ("fullscreen", exam.fullscreen_required),
                ) if on],
                "time_left_seconds": max(0, int((deadline - now).total_seconds())) if state == "in_progress" else None,
                "submitted_at": a.submitted_at or (sess.submitted_at if sess else None),
                "cancellation_reason": exam.cancellation_reason if state == "cancelled" else None,
                "result": result,
            })

        upcoming_states = ("in_progress", "open", "upcoming")
        upcoming = sorted((i for i in items if i["state"] in upcoming_states),
                          key=lambda i: (upcoming_states.index(i["state"]), i["start_time"]))
        past = sorted((i for i in items if i["state"] not in upcoming_states),
                      key=lambda i: i["submitted_at"] or i["start_time"], reverse=True)
        return upcoming + past

    @staticmethod
    def get_my_results(db: Session, user: User) -> list[dict]:
        from app.models.risk_report import ProctorRiskReport

        attempts = ExamService._graded_attempts(db, user=user)
        session_ids = [sess.id for _, sess in attempts]
        risk_by_session = dict(
            db.query(ProctorRiskReport.exam_session_id, ProctorRiskReport.risk_score)
            .filter(ProctorRiskReport.exam_session_id.in_(session_ids))
            .all()
        ) if session_ids else {}
        totals = dict(
            db.query(ExamQuestion.exam_id, sa_func.count(ExamQuestion.id))
            .filter(ExamQuestion.exam_id.in_([a.exam_id for a, _ in attempts]))
            .group_by(ExamQuestion.exam_id)
            .all()
        ) if attempts else {}

        results = []
        for a, sess in attempts:
            exam = a.exam
            results.append({
                "exam_id": a.exam_id,
                "exam_title": exam.title if exam else "",
                "exam_subject": exam.subject if exam else "",
                "total_marks": exam.total_marks if exam else 0,
                "submitted_at": a.submitted_at,
                "score_percentage": sess.score_percentage,
                "correct_count": sess.correct_count,
                "total_questions": totals.get(a.exam_id, 0),
                "integrity_percentage": integrity_from_risk(risk_by_session.get(sess.id)),
            })
        return results

    @staticmethod
    def get_core_analytics(db: Session, user: User) -> dict:
        attempts = ExamService._graded_attempts(db, user=user)
        empty = {
            "overall_average_score": None,
            "highest_score": None,
            "lowest_score": None,
            "pass_percentage": None,
            "total_exams_completed": len(attempts),
            "total_exams_attempted": 0,
            "total_time_spent_seconds": 0,
            "average_time_per_exam_seconds": 0,
        }
        scored = [(a, sess) for a, sess in attempts if sess.score_percentage is not None]
        if not scored:
            return empty

        scores = [sess.score_percentage for _, sess in scored]
        passed = 0
        for a, sess in scored:
            exam = a.exam
            if (sess.score_percentage / 100.0) * exam.total_marks >= exam.pass_mark:
                passed += 1

        total_time = db.query(
            sa_func.coalesce(sa_func.sum(StudentAnswer.time_spent_seconds), 0)
        ).filter(
            StudentAnswer.exam_session_id.in_([sess.id for _, sess in scored]),
        ).scalar() or 0

        return {
            "overall_average_score": round(sum(scores) / len(scores), 2),
            "highest_score": round(max(scores), 2),
            "lowest_score": round(min(scores), 2),
            "pass_percentage": round((passed / len(scores)) * 100, 2),
            "total_exams_completed": len(attempts),
            "total_exams_attempted": len(scores),
            "total_time_spent_seconds": total_time,
            "average_time_per_exam_seconds": round(total_time / len(scores)),
        }

    @staticmethod
    def get_weekly_progress(db: Session, user: User) -> dict:
        attempts = [
            (a, sess) for a, sess in ExamService._graded_attempts(db, user=user)
            if a.submitted_at is not None and sess.score_percentage is not None
        ]
        if not attempts:
            return {"weekly_progress": [], "has_data": False}

        week_map = {}
        for a, sess in attempts:
            submitted = _to_utc_naive(a.submitted_at)
            iso_year, iso_week, _ = submitted.isocalendar()
            key = f"{iso_year}-W{iso_week:02d}"
            if key not in week_map:
                week_map[key] = {
                    "scores": [],
                    "week_start": datetime.fromisocalendar(iso_year, iso_week, 1),
                    "week_end": datetime.fromisocalendar(iso_year, iso_week, 7),
                }
            week_map[key]["scores"].append(sess.score_percentage)

        weekly_progress = []
        for key in sorted(week_map.keys()):
            entry = week_map[key]
            scores = entry["scores"]
            weekly_progress.append({
                "week_start": entry["week_start"].strftime("%Y-%m-%d"),
                "week_end": entry["week_end"].strftime("%Y-%m-%d"),
                "average_score": round(sum(scores) / len(scores), 2) if scores else None,
                "exams_count": len(scores),
            })

        return {"weekly_progress": weekly_progress, "has_data": True}

    @staticmethod
    def get_learning_streak(db: Session, user: User) -> dict:
        assignment_dates = (
            db.query(ExamAssignment.submitted_at)
            .filter(
                ExamAssignment.student_id == user.id,
                ExamAssignment.status == "submitted",
                ExamAssignment.submitted_at.isnot(None),
            )
            .all()
        )
        if not assignment_dates:
            return {"current_streak": 0, "longest_streak": 0, "has_data": False}

        unique_days = set()
        for (d,) in assignment_dates:
            if d.tzinfo:
                d = d.astimezone(timezone.utc).replace(tzinfo=None)
            unique_days.add(d.date())

        sorted_days = sorted(unique_days)
        if not sorted_days:
            return {"current_streak": 0, "longest_streak": 0, "has_data": False}

        from datetime import timedelta as td
        longest = 1
        current_run = 1
        for i in range(1, len(sorted_days)):
            if (sorted_days[i] - sorted_days[i - 1]).days == 1:
                current_run += 1
                longest = max(longest, current_run)
            else:
                current_run = 1

        today = datetime.now(timezone.utc).date()
        yesterday = today - td(days=1)
        if sorted_days[-1] in (today, yesterday):
            current_streak = 1
            for i in range(len(sorted_days) - 2, -1, -1):
                if (sorted_days[i + 1] - sorted_days[i]).days == 1:
                    current_streak += 1
                else:
                    break
        else:
            current_streak = 0

        return {"current_streak": current_streak, "longest_streak": longest, "has_data": True}

    @staticmethod
    def get_topic_mastery(db: Session, user: User) -> dict:
        attempts = ExamService._graded_attempts(db, user=user)
        if not attempts:
            return {"topics": [], "has_data": False}

        topic_stats = {}
        for _, sess in attempts:
            # Topic-level detail needs the per-question grades; this is the
            # same grader that produced the stored score.
            for g in grade_session(db, sess).questions:
                if not g.answered:
                    continue
                stats = topic_stats.setdefault(g.topic, {
                    "topic": g.topic, "subject": g.subject, "total_questions": 0, "correct_count": 0,
                })
                stats["total_questions"] += 1
                if g.is_correct:
                    stats["correct_count"] += 1

        topics = []
        for t in sorted(topic_stats.keys(), key=lambda x: x or ""):
            st = topic_stats[t]
            avg = round((st["correct_count"] / st["total_questions"]) * 100, 2) if st["total_questions"] > 0 else None
            level = "unknown"
            if avg is not None:
                level = "strong" if avg >= 75 else ("average" if avg >= 40 else "weak")
            topics.append({
                "topic": st["topic"],
                "subject": st["subject"],
                "average_score": avg,
                "total_questions": st["total_questions"],
                "correct_count": st["correct_count"],
                "status": level,
            })

        return {"topics": topics, "has_data": len(topics) > 0}

    # ── Ranking ──
    @staticmethod
    def _average_scores(db: Session, student_ids: list[int] | None = None) -> dict[int, float]:
        """Average stored score per student, in one aggregate query."""
        from app.services.grading import backfill_grades
        backfill_grades(db)
        latest = (
            db.query(sa_func.max(ExamSession.id))
            .join(ExamAssignment, ExamSession.assignment_id == ExamAssignment.id)
            .filter(
                ExamSession.status == "submitted",
                ExamSession.score_percentage.isnot(None),
                ExamAssignment.status.in_(["submitted", "reviewed"]),
            )
            .group_by(ExamSession.assignment_id)
        )
        held = db.query(Exam.id).filter(Exam.results_release == "manual", Exam.results_published_at.is_(None))
        q = (
            db.query(ExamSession.student_id, sa_func.avg(ExamSession.score_percentage))
            .filter(ExamSession.id.in_(latest), ExamSession.exam_id.notin_(held))
        )
        if student_ids is not None:
            q = q.filter(ExamSession.student_id.in_(student_ids))
        return {sid: round(avg, 2) for sid, avg in q.group_by(ExamSession.student_id).all()}

    @staticmethod
    def get_ranking(db: Session, user: User) -> dict:
        no_rank = {
            "institution_rank": None,
            "department_rank": None,
            "batch_rank": None,
            "overall_rank": None,
            "has_data": False,
        }
        student_scores = ExamService._average_scores(db)
        my_score = student_scores.get(user.id)
        if my_score is None:
            return no_rank

        students = db.query(User.id, User.institution_id, User.department_id, User.batch).filter(
            User.role == "student", User.id.in_(list(student_scores)),
        ).all()

        def _compute_rank(candidate_ids: set[int], label: str) -> dict | None:
            filtered = {sid: sc for sid, sc in student_scores.items() if sid in candidate_ids}
            if not filtered or user.id not in filtered:
                return None
            sorted_ids = sorted(filtered, key=lambda sid: (-filtered[sid], sid))
            return {
                "rank": sorted_ids.index(user.id) + 1,
                "total_students": len(sorted_ids),
                "average_score": my_score,
                "label": label,
            }

        same_institution = {s.id for s in students if s.institution_id == user.institution_id}
        same_department = {s.id for s in students if s.department_id == user.department_id}
        same_batch = {s.id for s in students if s.batch and s.batch == user.batch}

        inst_label = (
            user.institution.name if user.institution and getattr(user.institution, "name", None)
            else f"Institution #{user.institution_id}" if user.institution_id
            else "Institution"
        )

        return {
            "institution_rank": _compute_rank(same_institution, inst_label) if user.institution_id else None,
            "department_rank": _compute_rank(same_department, user.department.name if user.department else "Department") if user.department_id else None,
            "batch_rank": _compute_rank(same_batch, f"Batch {user.batch}") if user.batch else None,
            "overall_rank": _compute_rank({s.id for s in students}, "Overall"),
            "has_data": True,
        }

    # ── Integrity Breakdown ──
    @staticmethod
    def get_integrity_breakdown(db: Session, user: User) -> dict:
        from app.models.proctor_event import ProctorEvent
        from app.models.risk_report import ProctorRiskReport

        reports = (
            db.query(ProctorRiskReport)
            .filter(ProctorRiskReport.student_id == user.id)
            .all()
        )
        if not reports:
            return {
                "overall_integrity": None,
                "integrity_by_exam": [],
                "event_breakdown": [],
                "has_data": False,
            }

        integrity_by_exam = []
        total_integrity_sum = 0.0
        total_weight = 0

        for r in reports:
            exam = db.query(Exam).filter(Exam.id == r.exam_id).first()
            integrity_pct = integrity_from_risk(r.risk_score)
            total_integrity_sum += integrity_pct
            total_weight += 1
            integrity_by_exam.append({
                "exam_id": r.exam_id,
                "exam_title": exam.title if exam else f"Exam #{r.exam_id}",
                "integrity_percentage": integrity_pct,
                "total_events": r.total_events,
            })

        overall_integrity = round(total_integrity_sum / total_weight, 2) if total_weight > 0 else None

        events = (
            db.query(
                ProctorEvent.event_type,
                ProctorEvent.severity,
                sa_func.count(ProctorEvent.id).label("cnt"),
            )
            .filter(ProctorEvent.student_id == user.id)
            .group_by(ProctorEvent.event_type, ProctorEvent.severity)
            .all()
        )
        event_breakdown = [
            {"event_type": e.event_type, "count": e.cnt, "severity": e.severity}
            for e in events
        ]

        return {
            "overall_integrity": overall_integrity,
            "integrity_by_exam": integrity_by_exam,
            "event_breakdown": event_breakdown,
            "has_data": True,
        }

    @staticmethod
    def _can_resume(db: Session, exam: Exam, user: User) -> bool:
        """A student given extra time can reopen their paper after the exam
        closed for everyone else, until their own time is up."""
        if exam.status != "completed" or exam.ended_at:
            return False
        session = (
            db.query(ExamSession)
            .filter(ExamSession.exam_id == exam.id, ExamSession.student_id == user.id,
                    ExamSession.status.in_(["downloaded", "started"]))
            .first()
        )
        return bool(session and ExamService.session_deadline(session, exam) > _utcnow_naive())

    @staticmethod
    def _checked_in_on_time(db: Session, exam: Exam, student_id: int, now: datetime) -> bool:
        """For exams without late entry: the student passed the security check
        before the start and is opening the paper right after it."""
        from app.models.pre_exam_check import PreExamCheck
        start = _to_utc_naive(exam.start_time)
        if now > start + CHECKED_IN_LEEWAY:
            return False
        return db.query(PreExamCheck.id).filter(
            PreExamCheck.student_id == student_id,
            PreExamCheck.exam_id == exam.id,
            PreExamCheck.passed.is_(True),
            PreExamCheck.created_at <= start,
            PreExamCheck.created_at >= now - PRE_EXAM_CHECK_VALIDITY,
        ).first() is not None

    # ── Offline Package ──
    @staticmethod
    def get_offline_package(
        db: Session,
        exam_id: int,
        user: User,
        ip_address: str | None = None,
        device_info: str | None = None,
    ) -> dict:
        exam = db.query(Exam).filter(Exam.id == exam_id).first()
        if not exam:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
        ExamService._refresh_exam_status(db, exam)
        if exam.status not in ("scheduled", "active") and not ExamService._can_resume(db, exam, user):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Exam is not available for download. Only scheduled or active exams can be downloaded.",
            )

        assignment = (
            db.query(ExamAssignment)
            .filter(
                ExamAssignment.exam_id == exam_id,
                ExamAssignment.student_id == user.id,
            )
            .first()
        )
        if not assignment:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to this exam",
            )
        if assignment.status in ("submitted", "reviewed"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You have already submitted this exam.",
            )
        # Nobody sees the questions before the start time. (The status was
        # brought up to date above, so "scheduled" means not started.)
        if exam.status == "scheduled":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This exam has not opened yet. Go back to your exams to see when it starts.",
            )

        # Resume the student's open session if there is one. Creating a new
        # session on every download reshuffled the paper, reset the timer and
        # made results read from an empty session.
        session = (
            db.query(ExamSession)
            .filter(
                ExamSession.assignment_id == assignment.id,
                ExamSession.status.in_(["downloaded", "started"]),
            )
            .order_by(ExamSession.downloaded_at.desc())
            .first()
        )

        now = _utcnow_naive()
        if session is None:
            # Entry rules only apply when the student first opens the exam,
            # not when they resume a session they already started.
            if exam.allow_late_entry is False and not ExamService._checked_in_on_time(db, exam, user.id, now):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Late entry is not allowed for this exam. The exam has already started.",
                )
            if exam.late_entry_cutoff_minutes > 0:
                cutoff = _to_utc_naive(exam.start_time) + timedelta(minutes=exam.late_entry_cutoff_minutes)
                if now > cutoff:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"The late entry window closed {exam.late_entry_cutoff_minutes} minutes after the exam start time.",
                    )

            if exam.registered_device_only:
                from app.models.device import Device
                device_count = db.query(Device).filter(Device.user_id == user.id).count()
                if device_count == 0:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="This exam requires a registered device. Register your device first via POST /devices/register.",
                    )

            # The pre-exam security check must have passed recently for this
            # exam. Without this, opening the exam URL directly skipped it.
            from app.models.pre_exam_check import PreExamCheck
            recent_pass = (
                db.query(PreExamCheck.id)
                .filter(
                    PreExamCheck.student_id == user.id,
                    PreExamCheck.exam_id == exam_id,
                    PreExamCheck.passed.is_(True),
                    PreExamCheck.created_at >= now - PRE_EXAM_CHECK_VALIDITY,
                )
                .first()
            )
            if not recent_pass:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Complete the pre-exam security check before starting this exam.",
                )

            session = ExamSession(
                exam_id=exam_id,
                student_id=user.id,
                assignment_id=assignment.id,
                session_token=secrets.token_urlsafe(48),
                status="downloaded",
                ip_address=ip_address,
                device_info=device_info,
                downloaded_at=now,
            )
            db.add(session)
            db.commit()
            db.refresh(session)

        session_token = session.session_token

        exam_questions = (
            db.query(ExamQuestion)
            .filter(ExamQuestion.exam_id == exam_id)
            .order_by(ExamQuestion.order_index)
            .all()
        )

        # Personal deadline: the student's own duration, counted from when the
        # exam opened for them, capped by the exam window (end + grace).
        deadline = ExamService.session_deadline(session, exam)
        time_remaining_seconds = max(0, int((deadline - now).total_seconds()))

        # Deterministic shuffle based on session_token
        rng = random.Random(session_token)

        exam_questions_list = list(exam_questions)
        if exam.randomize_questions:
            rng.shuffle(exam_questions_list)

        questions_data = []
        for eq in exam_questions_list:
            q = eq.question
            opts = q.options
            if exam.shuffle_options and q.question_type == "mcq" and opts:
                try:
                    parsed = json.loads(opts) if isinstance(opts, str) else list(opts)
                    rng.shuffle(parsed)
                    opts = json.dumps(parsed)
                except (json.JSONDecodeError, TypeError):
                    pass
            questions_data.append({
                "id": q.id,
                "subject": q.subject,
                "topic": q.topic,
                "difficulty": q.difficulty,
                "question_type": q.question_type,
                "question_text": q.question_text,
                "options": opts,
                "marks": eq.marks,
                # An explanation often gives the answer away; students see it
                # in the answer review, if the teacher shares it.
                "explanation": None,
                "order_index": eq.order_index,
            })

        return {
            "exam": exam,
            "questions": questions_data,
            "assignment_id": assignment.id,
            "session_token": session_token,
            "downloaded_at": session.downloaded_at,
            "time_remaining_seconds": time_remaining_seconds,
            "enabled_event_types": ProctorService.enabled_event_types(exam),
            "vision_proctoring_enabled": bool(settings.VISION_PROCTORING_ENABLED and settings.OPENAI_API_KEY),
        }


    # ── Answer Sync ──

    @staticmethod
    def sync_answers(
        db: Session,
        exam_id: int,
        user: User,
        body: AnswerSyncRequest,
    ) -> dict:
        session = db.query(ExamSession).filter(
            ExamSession.session_token == body.session_token,
        ).first()
        if not session:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
        if session.student_id != user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Session does not belong to this student")
        if session.exam_id != exam_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Session does not match this exam")

        # ── Device binding check ──
        # If the session has been bound to a device, reject requests that either
        # lack a fingerprint or provide a different one.
        if session.device_fingerprint:
            if not body.device_fingerprint:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="This session is bound to a device. Provide device_fingerprint.",
                )
            if body.device_fingerprint != session.device_fingerprint:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Device fingerprint mismatch. This session is bound to another device.",
                )
        assignment = session.assignment
        if assignment.status in ("submitted", "reviewed") or session.status == "submitted":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Exam already submitted. Only a teacher can reopen it.",
            )

        now = datetime.now(timezone.utc)
        now_naive = now.replace(tzinfo=None)
        exam = session.exam
        # The student's own time limit (duration from when they opened the
        # exam, capped by the exam window), plus a short allowance for the
        # final sync to arrive. The server used to accept answers for the
        # whole exam window, whatever the duration.
        deadline = ExamService.session_deadline(session, exam)
        if deadline + SYNC_ALLOWANCE <= now_naive:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Your time for this exam is over. Answers can no longer be synced.",
            )

        # Only questions that are part of this exam can be answered.
        exam_question_ids = {
            qid for (qid,) in db.query(ExamQuestion.question_id).filter(ExamQuestion.exam_id == exam_id).all()
        }
        unknown = sorted({item.question_id for item in body.answers} - exam_question_ids)
        if unknown:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Question(s) {', '.join(map(str, unknown[:10]))} are not part of this exam.",
            )

        if session.status == "downloaded":
            session.status = "started"

        existing = db.query(StudentAnswer).filter(
            StudentAnswer.exam_session_id == session.id,
        ).all()
        existing_map = {a.question_id: a for a in existing}

        for item in body.answers:
            if item.question_id in existing_map:
                ans = existing_map[item.question_id]
                ans.answer_text = item.answer_text
                ans.selected_option = item.selected_option
                ans.answer_type = item.answer_type
                ans.local_saved_at = item.local_saved_at
                ans.synced_at = now
                ans.sync_status = "synced"
                ans.word_count = item.word_count
                ans.edit_count = item.edit_count
                ans.time_spent_seconds = item.time_spent_seconds
            else:
                ans = StudentAnswer(
                    exam_session_id=session.id,
                    exam_id=exam_id,
                    student_id=user.id,
                    question_id=item.question_id,
                    answer_text=item.answer_text,
                    selected_option=item.selected_option,
                    answer_type=item.answer_type,
                    local_saved_at=item.local_saved_at,
                    synced_at=now,
                    sync_status="synced",
                    word_count=item.word_count,
                    edit_count=item.edit_count,
                    time_spent_seconds=item.time_spent_seconds,
                )
                db.add(ans)

        submitted_at = None
        if body.final_submission:
            ExamService._close_session(db, session, now_naive)
            submitted_at = now

        db.commit()

        return {
            "message": "Answers synced successfully",
            "synced_count": len(body.answers),
            "session_status": session.status,
            "submitted_at": submitted_at,
        }

    @staticmethod
    def get_my_submission(db: Session, exam_id: int, user: User) -> dict:
        assignment = db.query(ExamAssignment).filter(
            ExamAssignment.exam_id == exam_id,
            ExamAssignment.student_id == user.id,
        ).first()
        if not assignment:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You are not assigned to this exam")

        session = db.query(ExamSession).filter(
            ExamSession.exam_id == exam_id,
            ExamSession.student_id == user.id,
            ExamSession.assignment_id == assignment.id,
        ).order_by((ExamSession.status == "submitted").desc(), ExamSession.downloaded_at.desc()).first()

        if not session:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No exam session found. Download the offline package first.")

        if session.status == "submitted" and assignment.exam is not None and not assignment.exam.results_visible:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="Your results have not been published yet.")

        answers = db.query(StudentAnswer).filter(
            StudentAnswer.exam_session_id == session.id,
        ).order_by(StudentAnswer.id).all()

        # One grader for every screen. A submitted session's score is stored
        # the first time it is graded; an open session is graded live.
        if session.status == "submitted":
            if ensure_graded(db, [session]):
                db.commit()
            score_percentage = session.score_percentage
            correct_count = session.correct_count
            pending_review = session.pending_review_count or 0
            total = db.query(ExamQuestion).filter(ExamQuestion.exam_id == exam_id).count()
            answered = sum(1 for a in answers if (a.answer_text or "").strip() or a.selected_option)
        else:
            grade = grade_session(db, session)
            score_percentage = grade.score_percentage
            correct_count = grade.correct_count
            pending_review = grade.pending_review_count
            total = grade.total_questions
            answered = grade.answered_count

        # Integrity = 100 - risk
        integrity_percentage = integrity_from_risk(ProctorService.calculate_risk_score(db, session.id))

        # Marks and comments from the teacher, in paper order.
        feedback = []
        if session.status == "submitted":
            by_question = {a.question_id: a for a in answers}
            exam_questions = (
                db.query(ExamQuestion)
                .filter(ExamQuestion.exam_id == exam_id)
                .order_by(ExamQuestion.order_index, ExamQuestion.id)
                .all()
            )
            for number, eq in enumerate(exam_questions, start=1):
                ans = by_question.get(eq.question_id)
                if ans and (ans.teacher_marks is not None or ans.teacher_comment) and eq.question:
                    feedback.append({
                        "question_number": number,
                        "question_text": eq.question.question_text,
                        "max_marks": float(eq.marks),
                        "teacher_marks": ans.teacher_marks,
                        "teacher_comment": ans.teacher_comment,
                    })

        return {
            "exam_id": exam_id,
            "assignment_id": assignment.id,
            "assignment_status": assignment.status,
            "submitted_at": assignment.submitted_at,
            "answers": answers,
            "total_questions": total,
            "answered_count": answered,
            "score_percentage": score_percentage,
            "correct_count": correct_count,
            "integrity_percentage": integrity_percentage,
            "pending_review_count": pending_review,
            "earned_marks": session.earned_marks if session.status == "submitted" else None,
            "total_marks": session.total_marks if session.status == "submitted" else None,
            "feedback": feedback,
            "answer_review": (assignment.exam.answer_review or "none") if assignment.exam else "none",
        }

    @staticmethod
    def get_my_review(db: Session, exam_id: int, user: User) -> dict:
        """The student's paper question by question, as far as the teacher's
        answer-review setting allows, once their result is released."""
        assignment = db.query(ExamAssignment).filter(
            ExamAssignment.exam_id == exam_id, ExamAssignment.student_id == user.id,
        ).first()
        if not assignment:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You are not assigned to this exam")
        exam = assignment.exam
        session = db.query(ExamSession).filter(
            ExamSession.assignment_id == assignment.id, ExamSession.status == "submitted",
        ).order_by(ExamSession.id.desc()).first()
        if not session:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="You have not submitted this exam.")
        if not exam.results_visible:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your results have not been published yet.")
        mode = exam.answer_review or "none"
        if mode not in ("answers", "full"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="Your teacher has not made answer review available for this exam.")

        grade = grade_session(db, session, exam)
        by_question = {g.question_id: g for g in grade.questions}
        answers = {a.question_id: a for a in db.query(StudentAnswer).filter(
            StudentAnswer.exam_session_id == session.id).all()}
        links = (
            db.query(ExamQuestion).filter(ExamQuestion.exam_id == exam_id)
            .order_by(ExamQuestion.order_index, ExamQuestion.id).all()
        )

        def options_of(q) -> list[str] | None:
            try:
                opts = json.loads(q.options) if q.options else None
            except (TypeError, ValueError):
                return None
            return [str(o) for o in opts] if isinstance(opts, list) else None

        items = []
        for number, eq in enumerate(links, start=1):
            q, g = eq.question, by_question.get(eq.question_id)
            if q is None or g is None:
                continue
            opts = options_of(q) if q.question_type == "mcq" else None
            ans = answers.get(eq.question_id)
            your = None
            if ans:
                your = (ans.answer_text or "").strip() or None
                sel = (ans.selected_option or "").strip()
                if your is None and sel:
                    if opts and sel.isdigit() and not exam.shuffle_options and int(sel) < len(opts):
                        your = opts[int(sel)]
                    else:
                        your = sel
            if not g.answered:
                verdict = "unanswered"
            elif g.needs_review:
                verdict = "pending"
            elif g.is_correct:
                verdict = "correct"
            elif g.teacher_marked and g.earned > 0:
                verdict = "partial"
            else:
                verdict = "wrong"
            item = {
                "number": number,
                "question_text": q.question_text,
                "question_type": q.question_type,
                "topic": q.topic,
                "options": opts,
                "your_answer": your,
                "marks": g.marks,
                "earned": None if verdict == "pending" else g.earned,
                "verdict": verdict,
                "teacher_comment": ans.teacher_comment if ans else None,
            }
            if mode == "full":
                correct = (q.correct_answer or "").strip()
                if opts and correct.isdigit() and int(correct) < len(opts):
                    correct = opts[int(correct)]
                item["correct_answer"] = correct or None
                item["explanation"] = q.explanation or None
            items.append(item)

        return {
            "exam_id": exam.id,
            "title": exam.title,
            "mode": mode,
            "earned_marks": grade.earned_marks,
            "total_marks": grade.total_marks,
            "questions": items,
        }

    # ── Device Binding ──

    @staticmethod
    def bind_device(
        db: Session,
        exam_id: int,
        user: User,
        session_token: str,
        device_fingerprint: str,
    ) -> dict:
        session = db.query(ExamSession).filter(
            ExamSession.session_token == session_token,
        ).first()

        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

        if session.student_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Session does not belong to this student",
            )

        if session.exam_id != exam_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Session does not match this exam",
            )

        if session.device_fingerprint and session.device_fingerprint != device_fingerprint:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Session is already bound to a different device.",
            )

        from app.models.device import Device

        device = db.query(Device).filter(
            Device.user_id == user.id,
            Device.device_fingerprint == device_fingerprint,
        ).first()

        if not device:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Device not registered. Register it first via POST /devices/register.",
            )

        session.device_fingerprint = device_fingerprint

        if session.status == "downloaded":
            session.status = "started"

        db.commit()
        db.refresh(session)

        return {
            "message": "Device bound successfully",
            "session_token": session.session_token,
            "device_fingerprint": session.device_fingerprint,
            "session_status": session.status,
        }