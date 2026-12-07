from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ExamMessage(Base):
    """A note from the teacher to students during an exam ("Q5 option C has
    a typo"). student_id empty: for everyone sitting the exam.

    from_student: a question a student asked the teacher instead. Only the
    teacher sees it; the answer is a normal note with reply_to_id set."""
    __tablename__ = "exam_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    exam_id: Mapped[int] = mapped_column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    sender_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    student_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    from_student: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The exam question it is about, if the student said so.
    question_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("questions.id", ondelete="SET NULL"), nullable=True)
    reply_to_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("exam_messages.id", ondelete="SET NULL"), nullable=True)
    # When the teacher answered it or marked it as seen.
    handled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
