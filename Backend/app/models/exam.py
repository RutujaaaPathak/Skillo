from datetime import datetime, timedelta, timezone

# pyrefly: ignore [missing-import]
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
# pyrefly: ignore [missing-import]
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Exam(Base):
    __tablename__ = "exams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    teacher_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    total_marks: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    is_offline_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    fullscreen_required: Mapped[bool] = mapped_column(Boolean, default=True)
    microphone_required: Mapped[bool] = mapped_column(Boolean, default=True)
    tab_switch_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    camera_required: Mapped[bool] = mapped_column(Boolean, default=True)
    voice_verification_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_monitoring_level: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    face_detection_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    multiple_person_detection_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    phone_detection_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    voice_monitoring_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    screen_monitoring_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    registered_device_only: Mapped[bool] = mapped_column(Boolean, default=False)
    randomize_questions: Mapped[bool] = mapped_column(Boolean, default=True)
    shuffle_options: Mapped[bool] = mapped_column(Boolean, default=True)
    negative_marking_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    negative_marks_per_question: Mapped[float] = mapped_column(Float, default=0.0)
    adaptive_difficulty_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    zero_knowledge_generation_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    exam_type: Mapped[str | None] = mapped_column(String(50), default="exam")
    difficulty_level: Mapped[str | None] = mapped_column(String(20), default="medium")
    passing_marks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The pass mark when the teacher sets none, kept from the rules of the day
    # it was made, so changing the rules never changes a result.
    pass_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=40)
    timezone: Mapped[str | None] = mapped_column(String(50), default="UTC")
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_start_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reschedule_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    grace_period_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    allow_late_entry: Mapped[bool] = mapped_column(Boolean, default=True)
    late_entry_cutoff_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    # When students see their result: "immediate" (right after submitting)
    # or "manual" (only once the teacher publishes, at results_published_at).
    results_release: Mapped[str] = mapped_column(String(20), nullable=False, default="immediate")
    results_published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # What students can look back at once their result is out: "none" (the
    # score only), "answers" (their answers and marks per question) or
    # "full" (also the correct answers and explanations).
    answer_review: Mapped[str] = mapped_column(String(20), nullable=False, default="none")
    # Live room: minutes added for everyone while the exam runs (power cut,
    # network drop), and when the teacher ended it early.
    extra_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, onupdate=lambda: datetime.now(timezone.utc))

    @property
    def results_visible(self) -> bool:
        return (self.results_release or "immediate") != "manual" or self.results_published_at is not None

    @property
    def pass_mark(self) -> int:
        return self.passing_marks or max(1, (self.total_marks or 0) * self.pass_percent // 100)

    teacher = relationship("User", lazy="joined")
    question_links = relationship("ExamQuestion", back_populates="exam", cascade="all, delete-orphan")
    assignments = relationship("ExamAssignment", back_populates="exam", cascade="all, delete-orphan")
    class_links = relationship("ExamClass", back_populates="exam", cascade="all, delete-orphan")


class ExamQuestion(Base):
    __tablename__ = "exam_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    exam_id: Mapped[int] = mapped_column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    question_id: Mapped[int] = mapped_column(Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    marks: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    exam = relationship("Exam", back_populates="question_links")
    question = relationship("Question", lazy="joined")


ASSIGNMENT_STATUSES = frozenset({"assigned", "started", "submitted", "reviewed"})
SESSION_STATUSES = frozenset({"downloaded", "started", "submitted", "synced"})
SYNC_STATUSES = frozenset({"pending", "synced"})


class ExamAssignment(Base):
    __tablename__ = "exam_assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    exam_id: Mapped[int] = mapped_column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    assigned_by: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="assigned")
    assigned_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Extra minutes for this student only (given before or during the exam).
    extra_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    exam = relationship("Exam", back_populates="assignments")
    student = relationship("User", foreign_keys=[student_id], lazy="joined")
    assigner = relationship("User", foreign_keys=[assigned_by], lazy="joined")


class ExamSession(Base):
    __tablename__ = "exam_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    exam_id: Mapped[int] = mapped_column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    assignment_id: Mapped[int] = mapped_column(Integer, ForeignKey("exam_assignments.id", ondelete="CASCADE"), nullable=False)
    session_token: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="downloaded")
  

    device_fingerprint: Mapped[str | None] = mapped_column(String(255), nullable=True)

    downloaded_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    device_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)

    # Score stored at submission by app.services.grading, so dashboards and
    # rankings read it instead of re-grading every exam on every request.
    score_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    earned_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    correct_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pending_review_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    graded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)

    exam = relationship("Exam", lazy="joined")
    student = relationship("User", foreign_keys=[student_id], lazy="joined")
    assignment = relationship("ExamAssignment", lazy="joined")
    answers = relationship("StudentAnswer", back_populates="session", cascade="all, delete-orphan")
    proctor_events = relationship("ProctorEvent", back_populates="session", cascade="all, delete-orphan")


class StudentAnswer(Base):
    __tablename__ = "student_answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    exam_session_id: Mapped[int] = mapped_column(Integer, ForeignKey("exam_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    exam_id: Mapped[int] = mapped_column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    question_id: Mapped[int] = mapped_column(Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    answer_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    selected_option: Mapped[str | None] = mapped_column(String(10), nullable=True)
    answer_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    local_saved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sync_status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    edit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    time_spent_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Set when the teacher marks a written answer; overrides the auto-grader.
    teacher_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    teacher_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    marked_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    marked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    session = relationship("ExamSession", back_populates="answers")
    question = relationship("Question", lazy="joined")
