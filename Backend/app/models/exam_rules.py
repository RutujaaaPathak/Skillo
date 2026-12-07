from sqlalchemy import Boolean, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ExamRules(Base):
    """The rules a new exam starts with. One row (id 1), made the first time
    an admin saves; until then the defaults in schemas/exam.py count."""
    __tablename__ = "exam_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    microphone_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    fullscreen_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    tab_switch_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    pass_percent: Mapped[int] = mapped_column(Integer, nullable=False)
