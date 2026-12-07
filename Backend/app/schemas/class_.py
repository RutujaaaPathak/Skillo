from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints, field_validator

# The lengths match the database columns.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Semester = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
AcademicYear = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)]


class ClassCreate(BaseModel):
    name: Name
    subject: Name
    semester: Semester | None = None
    academic_year: AcademicYear | None = None
    description: str | None = None


class ClassUpdate(BaseModel):
    """Only the fields that are sent change."""
    name: Name = ""
    subject: Name = ""
    semester: Semester | None = None
    academic_year: AcademicYear | None = None
    description: str | None = None
    status: Literal["active", "archived"] = "active"


class ClassMemberResponse(BaseModel):
    id: int
    student_id: int
    student_name: str
    student_email: str
    joined_at: datetime
    status: str


class ClassResponse(BaseModel):
    id: int
    name: str
    code: str
    subject: str
    teacher_id: int
    teacher_name: str
    semester: str | None = None
    academic_year: str | None = None
    description: str | None = None
    status: str
    student_count: int = 0
    exam_count: int = 0
    created_at: datetime
    updated_at: datetime | None = None


class JoinClassRequest(BaseModel):
    code: str

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if len(cleaned) != 6:
            raise ValueError("Class code must be exactly 6 characters")
        return cleaned


class JoinClassResponse(BaseModel):
    id: int
    name: str
    subject: str
    # Exams of this class the student did not get, because they overlap
    # another exam they already have.
    clashing_exams: list[str] = []


class RegenerateCodeResponse(BaseModel):
    code: str


class ClassExam(BaseModel):
    """An exam given to a class, and how far that class is with it."""
    exam_id: int
    exam_title: str
    subject: str
    status: str
    assign_to_future_members: bool
    class_size: int
    total_students: int  # members of this class who have the exam
    completed: int
    in_progress: int
    not_started: int


class StudentClassExam(BaseModel):
    exam_id: int
    exam_title: str
    subject: str
    status: str
    duration_minutes: int
    total_marks: int
    start_time: datetime
    end_time: datetime
    progress: Literal["not_started", "in_progress", "submitted"]
