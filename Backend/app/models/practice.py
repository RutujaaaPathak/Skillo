from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PracticeQuiz(Base):
    """A student's practice on one topic. Kept apart from exam sessions, so
    it never touches marks, rankings or reports."""
    __tablename__ = "practice_quizzes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    topic: Mapped[str] = mapped_column(String(255), nullable=False)
    question_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    # {question id: {"answer": text, "correct": true, false, or null until
    # the student has compared a written answer with the model answer}}
    answers: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
