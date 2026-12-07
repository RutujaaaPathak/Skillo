import secrets
import string

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.class_group import ClassGroup, ClassMember, ExamClass
from app.models.exam import Exam, ExamAssignment, ExamSession
from app.models.user import User
from app.schemas.class_ import ClassCreate, ClassExam, ClassUpdate, StudentClassExam
from app.services.exam_service import ExamService

# Without the characters people mix up when reading a code aloud.
CODE_CHARS = [c for c in string.ascii_uppercase + string.digits if c not in "O0I1"]


def _unique_code(db: Session) -> str:
    for _ in range(100):
        code = "".join(secrets.choice(CODE_CHARS) for _ in range(6))
        if not db.query(ClassGroup.id).filter(ClassGroup.code == code).first():
            return code
    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to generate unique class code")


def _progress(db: Session, exam_id: int, student_ids: list[int]) -> dict[int, str]:
    """How far each of these students is with the exam. Students who do not
    have the exam are left out."""
    rows = db.query(ExamAssignment).filter(
        ExamAssignment.exam_id == exam_id, ExamAssignment.student_id.in_(student_ids)).all()
    opened = {aid for (aid,) in db.query(ExamSession.assignment_id).filter(
        ExamSession.exam_id == exam_id, ExamSession.student_id.in_(student_ids)).all()}
    return {
        a.student_id: "submitted" if a.status in ("submitted", "reviewed") else "in_progress" if a.id in opened else "not_started"
        for a in rows
    }


class ClassService:

    @staticmethod
    def create_class(db: Session, data: ClassCreate, teacher: User) -> ClassGroup:
        cls = ClassGroup(**data.model_dump(), code=_unique_code(db), teacher_id=teacher.id)
        db.add(cls)
        db.commit()
        db.refresh(cls)
        return cls

    @staticmethod
    def get_teacher_classes(db: Session, teacher: User) -> list[ClassGroup]:
        return (
            db.query(ClassGroup)
            .filter(ClassGroup.teacher_id == teacher.id)
            .order_by(ClassGroup.created_at.desc())
            .all()
        )

    @staticmethod
    def get_class_by_id(db: Session, class_id: int, teacher: User) -> ClassGroup:
        cls = db.get(ClassGroup, class_id)
        if not cls:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found")
        if cls.teacher_id != teacher.id and teacher.role != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
        return cls

    @staticmethod
    def update_class(db: Session, class_id: int, data: ClassUpdate, teacher: User) -> ClassGroup:
        cls = ClassService.get_class_by_id(db, class_id, teacher)
        for key, value in data.model_dump(exclude_unset=True).items():
            setattr(cls, key, value)
        db.commit()
        db.refresh(cls)
        return cls

    @staticmethod
    def _members(db: Session, class_id: int) -> list[ClassMember]:
        return (
            db.query(ClassMember)
            .filter(ClassMember.class_id == class_id, ClassMember.status == "active")
            .order_by(ClassMember.joined_at.desc())
            .all()
        )

    @staticmethod
    def get_class_members(db: Session, class_id: int, teacher: User) -> list[ClassMember]:
        ClassService.get_class_by_id(db, class_id, teacher)
        return ClassService._members(db, class_id)

    @staticmethod
    def remove_student(db: Session, class_id: int, student_id: int, teacher: User) -> None:
        """Exams they already have stay theirs."""
        ClassService.get_class_by_id(db, class_id, teacher)
        member = db.query(ClassMember).filter_by(class_id=class_id, student_id=student_id, status="active").first()
        if not member:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found in this class")
        member.status = "removed"
        db.commit()

    @staticmethod
    def regenerate_code(db: Session, class_id: int, teacher: User) -> str:
        cls = ClassService.get_class_by_id(db, class_id, teacher)
        cls.code = _unique_code(db)
        db.commit()
        return cls.code

    @staticmethod
    def assign_exam(db: Session, class_id: int, exam_id: int, assign_to_future_members: bool, teacher: User) -> int:
        """Give the exam to everyone in the class who does not have it yet, so
        doing it again catches up students who joined later. The members chose
        to join, so they need not be from the teacher's institution."""
        ClassService.get_class_by_id(db, class_id, teacher)
        exam = ExamService.get_by_id(db, exam_id, teacher)
        members = [m.student_id for m in ClassService._members(db, class_id)]
        added = ExamService.add_assignments(db, exam, members, teacher.id)
        link = db.query(ExamClass).filter_by(exam_id=exam_id, class_id=class_id).first()
        if not link:
            link = ExamClass(exam_id=exam_id, class_id=class_id)
            db.add(link)
        link.assign_to_future_members = assign_to_future_members
        db.commit()
        return len(added)

    @staticmethod
    def get_class_exams(db: Session, class_id: int, teacher: User) -> list[ClassExam]:
        ClassService.get_class_by_id(db, class_id, teacher)
        members = [m.student_id for m in ClassService._members(db, class_id)]
        links = db.query(ExamClass).filter(ExamClass.class_id == class_id).order_by(ExamClass.assigned_at.desc()).all()
        results = []
        for link in links:
            states = list(_progress(db, link.exam_id, members).values())
            results.append(ClassExam(
                exam_id=link.exam_id, exam_title=link.exam.title, subject=link.exam.subject, status=link.exam.status,
                assign_to_future_members=bool(link.assign_to_future_members),
                class_size=len(members), total_students=len(states), completed=states.count("submitted"),
                in_progress=states.count("in_progress"), not_started=states.count("not_started"),
            ))
        return results

    @staticmethod
    def join_class(db: Session, code: str, student: User) -> tuple[ClassGroup, list[str]]:
        """Join, and get the exams meant for later members too. Also returns the
        titles of those exams the student cannot have because of a clash."""
        cls = db.query(ClassGroup).filter(ClassGroup.code == code).first()
        if not cls:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found. Please check the code.")
        if cls.status != "active":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This class is no longer accepting students.")

        already = HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You are already a member of this class.")
        member = db.query(ClassMember).filter_by(class_id=cls.id, student_id=student.id).first()
        if member and member.status == "active":
            raise already
        if member:
            member.status = "active"
        else:
            db.add(ClassMember(class_id=cls.id, student_id=student.id))
        try:
            db.flush()
        except IntegrityError:  # the button was pressed twice
            db.rollback()
            raise already

        exams = (
            db.query(Exam).join(ExamClass, ExamClass.exam_id == Exam.id)
            .filter(ExamClass.class_id == cls.id, ExamClass.assign_to_future_members.is_(True),
                    Exam.status.in_(["scheduled", "active"]))
            .order_by(Exam.start_time).all()
        )
        clashing = []
        for exam in exams:
            has_it = db.query(ExamAssignment.id).filter_by(exam_id=exam.id, student_id=student.id).first()
            if has_it:
                continue
            if ExamService.clashing_students(db, exam, [student.id]):
                clashing.append(exam.title)
            else:
                ExamService.add_assignments(db, exam, [student.id], cls.teacher_id)
        db.commit()
        return cls, clashing

    @staticmethod
    def get_student_classes(db: Session, student: User) -> list[ClassGroup]:
        return (
            db.query(ClassGroup).join(ClassMember, ClassMember.class_id == ClassGroup.id)
            .filter(ClassMember.student_id == student.id, ClassMember.status == "active", ClassGroup.status == "active")
            .order_by(ClassGroup.created_at.desc())
            .all()
        )

    @staticmethod
    def get_student_class(db: Session, class_id: int, student: User) -> ClassGroup:
        cls = next((c for c in ClassService.get_student_classes(db, student) if c.id == class_id), None)
        if not cls:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found or you are not a member")
        return cls

    @staticmethod
    def get_student_class_exams(db: Session, class_id: int, student: User) -> list[StudentClassExam]:
        """This class's exams that the student has."""
        ClassService.get_student_class(db, class_id, student)
        exams = (
            db.query(Exam).join(ExamClass, ExamClass.exam_id == Exam.id)
            .filter(ExamClass.class_id == class_id).order_by(Exam.start_time.desc()).all()
        )
        results = []
        for exam in exams:
            progress = _progress(db, exam.id, [student.id]).get(student.id)
            if progress:
                results.append(StudentClassExam(
                    exam_id=exam.id, exam_title=exam.title, subject=exam.subject, status=exam.status,
                    duration_minutes=exam.duration_minutes, total_marks=exam.total_marks,
                    start_time=exam.start_time, end_time=exam.end_time, progress=progress,
                ))
        return results
