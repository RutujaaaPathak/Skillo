from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Notification(Base):
    __tablename__ = "notifications"
    # One notice per student, exam and kind (other notices leave both empty).
    __table_args__ = (Index("uq_notification_exam_kind", "user_id", "exam_id", "kind", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(50), nullable=False, default="exam")
    # Exam notices: what happened (see notification_service), to which exam,
    # and when that exam starts.
    kind: Mapped[str | None] = mapped_column(String(30), nullable=True)
    exam_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    event_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
