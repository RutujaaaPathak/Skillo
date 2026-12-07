from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import require_student, require_teacher_or_admin
from app.database import get_db
from app.models.class_group import ClassGroup, ClassMember, ExamClass
from app.models.user import User
from app.schemas.class_ import (
    ClassCreate,
    ClassExam,
    ClassMemberResponse,
    ClassResponse,
    ClassUpdate,
    JoinClassRequest,
    JoinClassResponse,
    RegenerateCodeResponse,
    StudentClassExam,
)
from app.services.class_service import ClassService

router = APIRouter(prefix="/classes", tags=["Classes"])


def _response(db: Session, cls: ClassGroup) -> ClassResponse:
    return ClassResponse(
        id=cls.id, name=cls.name, code=cls.code, subject=cls.subject,
        teacher_id=cls.teacher_id, teacher_name=cls.teacher.name,
        semester=cls.semester, academic_year=cls.academic_year, description=cls.description, status=cls.status,
        student_count=db.query(func.count(ClassMember.id)).filter(
            ClassMember.class_id == cls.id, ClassMember.status == "active").scalar(),
        exam_count=db.query(func.count(ExamClass.id)).filter(ExamClass.class_id == cls.id).scalar(),
        created_at=cls.created_at, updated_at=cls.updated_at,
    )


# ── Teacher ──

@router.get("", response_model=list[ClassResponse])
def get_teacher_classes(db: Session = Depends(get_db), current_user: User = Depends(require_teacher_or_admin)):
    return [_response(db, c) for c in ClassService.get_teacher_classes(db, current_user)]


@router.post("", response_model=ClassResponse, status_code=201)
def create_class(body: ClassCreate, db: Session = Depends(get_db), current_user: User = Depends(require_teacher_or_admin)):
    return _response(db, ClassService.create_class(db, body, current_user))


@router.get("/{class_id}", response_model=ClassResponse)
def get_class_detail(class_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_teacher_or_admin)):
    return _response(db, ClassService.get_class_by_id(db, class_id, current_user))


@router.put("/{class_id}", response_model=ClassResponse)
def update_class(
    class_id: int,
    body: ClassUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    return _response(db, ClassService.update_class(db, class_id, body, current_user))


@router.get("/{class_id}/members", response_model=list[ClassMemberResponse])
def get_class_members(class_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_teacher_or_admin)):
    return [
        ClassMemberResponse(id=m.id, student_id=m.student_id, student_name=m.student.name,
                            student_email=m.student.email, joined_at=m.joined_at, status=m.status)
        for m in ClassService.get_class_members(db, class_id, current_user)
    ]


@router.delete("/{class_id}/members/{student_id}", status_code=204)
def remove_student(
    class_id: int,
    student_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    ClassService.remove_student(db, class_id, student_id, current_user)


@router.post("/{class_id}/regenerate-code", response_model=RegenerateCodeResponse)
def regenerate_code(class_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_teacher_or_admin)):
    return {"code": ClassService.regenerate_code(db, class_id, current_user)}


@router.post("/{class_id}/assign-exam", status_code=201)
def assign_exam_to_class(
    class_id: int,
    exam_id: int = Query(...),
    assign_to_future_members: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    return {"assigned_count": ClassService.assign_exam(db, class_id, exam_id, assign_to_future_members, current_user)}


@router.get("/{class_id}/exams", response_model=list[ClassExam])
def get_class_exams(class_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_teacher_or_admin)):
    return ClassService.get_class_exams(db, class_id, current_user)


# ── Student ──

@router.post("/join", response_model=JoinClassResponse, status_code=201)
def join_class(body: JoinClassRequest, db: Session = Depends(get_db), current_user: User = Depends(require_student)):
    cls, clashing = ClassService.join_class(db, body.code, current_user)
    return JoinClassResponse(id=cls.id, name=cls.name, subject=cls.subject, clashing_exams=clashing)


@router.get("/student/classes", response_model=list[ClassResponse])
def get_student_classes(db: Session = Depends(get_db), current_user: User = Depends(require_student)):
    return [_response(db, c) for c in ClassService.get_student_classes(db, current_user)]


@router.get("/student/{class_id}", response_model=ClassResponse)
def get_student_class_detail(class_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_student)):
    return _response(db, ClassService.get_student_class(db, class_id, current_user))


@router.get("/student/{class_id}/exams", response_model=list[StudentClassExam])
def get_student_class_exams(class_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_student)):
    return ClassService.get_student_class_exams(db, class_id, current_user)
