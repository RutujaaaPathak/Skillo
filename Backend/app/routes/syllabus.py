from collections import defaultdict
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_teacher_or_admin
from app.database import get_db
from app.models.syllabus import Syllabus
from app.models.user import User
from app.schemas.syllabus import SyllabusCreate, SyllabusResponse, SyllabusSubjectResponse, SyllabusUpdate
from app.services.syllabus_parser import (
    MAX_FILE_BYTES, MAX_TOPICS, SyllabusFileError, file_text, normalize, parse_syllabus,
)

router = APIRouter(prefix="/syllabus", tags=["Syllabus"])


def _response(s: Syllabus) -> SyllabusResponse:
    return SyllabusResponse(
        id=s.id,
        teacher_id=s.teacher_id,
        subject=s.subject,
        topic=s.topic,
        chapter=s.chapter,
        unit=s.unit,
        description=s.description,
        learning_outcomes=s.learning_outcomes,
        completed=bool(s.completed),
        is_active=s.is_active,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


@router.get("", response_model=list[SyllabusResponse])
def list_syllabus(
    subject: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(Syllabus).filter(Syllabus.is_active == True)
    if current_user.role == "teacher":
        q = q.filter(Syllabus.teacher_id == current_user.id)
    if subject:
        q = q.filter(Syllabus.subject.ilike(f"%{subject}%"))
    return [_response(s) for s in q.order_by(Syllabus.subject, Syllabus.chapter, Syllabus.topic).all()]


@router.get("/subjects", response_model=list[SyllabusSubjectResponse])
def list_syllabus_subjects(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from sqlalchemy import func
    q = db.query(Syllabus.subject, func.count(Syllabus.id)).filter(Syllabus.is_active == True)
    if current_user.role == "teacher":
        q = q.filter(Syllabus.teacher_id == current_user.id)
    rows = q.group_by(Syllabus.subject).order_by(Syllabus.subject).all()
    return [SyllabusSubjectResponse(subject=r[0], topic_count=r[1]) for r in rows]


# ── Bringing in a whole syllabus at once ──

class ImportEntry(BaseModel):
    unit: str | None = None
    chapter: str | None = None
    topic: str
    description: str | None = None


class ImportPreviewEntry(ImportEntry):
    exists: bool = False  # already in this teacher's syllabus for the subject


class ImportPreview(BaseModel):
    entries: list[ImportPreviewEntry]


class ImportRequest(BaseModel):
    subject: str
    entries: list[ImportEntry]


class ImportResult(BaseModel):
    created: int
    skipped: int


def _own_entries(db: Session, user: User, subject: str | None = None) -> list[Syllabus]:
    q = db.query(Syllabus).filter(Syllabus.is_active == True)  # noqa: E712
    if user.role != "admin":
        q = q.filter(Syllabus.teacher_id == user.id)
    rows = q.all()
    if subject is not None:
        rows = [s for s in rows if normalize(s.subject) == normalize(subject)]
    return rows


def _short(value: str | None, limit: int = 255) -> str | None:
    value = (value or "").strip()
    return value[:limit] or None


@router.post("/import/preview", response_model=ImportPreview)
async def import_preview(
    subject: str = Form(""),
    text: str = Form(""),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    """Read pasted text or a file into topics for the teacher to check.
    Nothing is saved here."""
    if file is not None and file.filename:
        try:
            text = file_text(file.filename, await file.read(MAX_FILE_BYTES + 1))
        except SyllabusFileError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    if not text.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Paste the syllabus text or choose a file.")
    entries = parse_syllabus(text)
    if not entries:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="No topics were found. Put each topic on its own line and try again.")
    existing = {normalize(s.topic) for s in _own_entries(db, current_user, subject)} if subject.strip() else set()
    return ImportPreview(entries=[ImportPreviewEntry(**e, exists=normalize(e["topic"]) in existing) for e in entries])


@router.post("/import", response_model=ImportResult, status_code=201)
def import_syllabus(
    body: ImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    """Save the checked topics. Topics already in the syllabus are skipped."""
    subject = _short(body.subject)
    if not subject:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose the subject for this syllabus.")
    if len(body.entries) > MAX_TOPICS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"At most {MAX_TOPICS} topics can be added at once.")
    have = {normalize(s.topic) for s in _own_entries(db, current_user, subject)}
    created = skipped = 0
    for e in body.entries:
        topic = _short(e.topic)
        key = normalize(topic)
        if not key or key in have:
            skipped += 1
            continue
        have.add(key)
        db.add(Syllabus(teacher_id=current_user.id, subject=subject, topic=topic, unit=_short(e.unit),
                        chapter=_short(e.chapter), description=_short(e.description, 5000)))
        created += 1
    db.commit()
    return ImportResult(created=created, skipped=skipped)


# ── Coverage: which syllabus topics the question bank covers ──

class CoverageTopic(BaseModel):
    syllabus_id: int
    subject: str
    unit: str | None = None
    chapter: str | None = None
    topic: str
    questions: int
    easy: int
    medium: int
    hard: int
    mcq: int
    written: int
    exams_used: int
    last_tested: datetime | None = None
    class_average: float | None = None
    status: str  # gap | thin | covered
    completed: bool = False  # the teacher has taught it


class OutsideTopic(BaseModel):
    subject: str
    topic: str
    questions: int


class CoverageSummary(BaseModel):
    topics: int
    completed: int
    covered: int
    thin: int
    gaps: int
    coverage: float | None = None  # % of topics with at least one question
    questions_in_syllabus: int
    questions_outside: int


class CoverageResponse(BaseModel):
    summary: CoverageSummary
    topics: list[CoverageTopic]
    outside: list[OutsideTopic]


THIN_BELOW = 3  # fewer questions than this is not enough to vary a paper


@router.get("/coverage", response_model=CoverageResponse)
def syllabus_coverage(
    subject: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    """For every syllabus topic: how many questions the bank has (by
    difficulty and type), how often it has been tested, and how the class did."""
    from app.models.exam import ExamQuestion
    from app.models.question import Question
    from app.routes.reports import _Data, _teacher_exams

    entries = _own_entries(db, current_user, subject or None)
    subjects = {normalize(s.subject) for s in entries}

    qq = db.query(Question).filter(Question.is_deleted == False)  # noqa: E712
    if current_user.role != "admin":
        qq = qq.filter(Question.teacher_id == current_user.id)
    bank = [q for q in qq.all() if normalize(q.subject) in subjects]
    by_topic = defaultdict(list)
    for q in bank:
        by_topic[(normalize(q.subject), normalize(q.topic))].append(q)

    # Exams (not drafts or cancelled) each question has been in.
    exams = {e.id: e for e in _teacher_exams(db, current_user)}
    used = defaultdict(set)
    for link in db.query(ExamQuestion).filter(ExamQuestion.exam_id.in_(list(exams) or [0])).all():
        used[link.question_id].add(link.exam_id)

    # How the class did on each topic, from the same grades as the reports.
    averages = {}
    if bank:
        data = _Data(db, list(exams.values()))
        for t in data.topics(data.sessions):
            averages[(normalize(t.subject), normalize(t.topic))] = t.average

    topics, matched = [], set()
    for s in sorted(entries, key=lambda s: (s.subject.lower(), (s.unit or "").lower(), (s.chapter or "").lower(), s.id)):
        key = (normalize(s.subject), normalize(s.topic))
        qs = by_topic.get(key, [])
        matched.add(key)
        exam_ids = set().union(*(used[q.id] for q in qs)) if qs else set()
        tested = [exams[i].start_time for i in exam_ids if i in exams]
        count = len(qs)
        topics.append(CoverageTopic(
            syllabus_id=s.id, subject=s.subject, unit=s.unit, chapter=s.chapter, topic=s.topic,
            questions=count,
            easy=sum(q.difficulty == "easy" for q in qs),
            medium=sum(q.difficulty == "medium" for q in qs),
            hard=sum(q.difficulty == "hard" for q in qs),
            mcq=sum(q.question_type == "mcq" for q in qs),
            written=sum(q.question_type != "mcq" for q in qs),
            exams_used=len(exam_ids), last_tested=max(tested) if tested else None,
            class_average=averages.get(key),
            status="gap" if count == 0 else ("thin" if count < THIN_BELOW else "covered"),
            completed=bool(s.completed),
        ))

    outside = [
        OutsideTopic(subject=qs[0].subject, topic=qs[0].topic, questions=len(qs))
        for key, qs in by_topic.items() if key not in matched
    ]
    outside.sort(key=lambda o: (-o.questions, o.topic.lower()))
    covered = sum(t.status == "covered" for t in topics)
    thin = sum(t.status == "thin" for t in topics)
    gaps = sum(t.status == "gap" for t in topics)
    return CoverageResponse(
        summary=CoverageSummary(
            topics=len(topics), completed=sum(t.completed for t in topics), covered=covered, thin=thin, gaps=gaps,
            coverage=round((covered + thin) / len(topics) * 100, 1) if topics else None,
            questions_in_syllabus=sum(t.questions for t in topics),
            questions_outside=sum(o.questions for o in outside),
        ),
        topics=topics, outside=outside,
    )


@router.get("/{syllabus_id}", response_model=SyllabusResponse)
def get_syllabus(
    syllabus_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = db.query(Syllabus).filter(Syllabus.id == syllabus_id).first()
    if not s:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Syllabus entry not found")
    if current_user.role != "admin" and s.teacher_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return _response(s)


@router.post("", response_model=SyllabusResponse, status_code=201)
def create_syllabus(
    body: SyllabusCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    s = Syllabus(
        teacher_id=current_user.id,
        subject=body.subject,
        topic=body.topic,
        chapter=body.chapter,
        unit=body.unit,
        description=body.description,
        learning_outcomes=body.learning_outcomes,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return _response(s)


@router.post("/bulk", response_model=list[SyllabusResponse], status_code=201)
def bulk_create_syllabus(
    body: list[SyllabusCreate],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    created = []
    for entry in body:
        s = Syllabus(
            teacher_id=current_user.id,
            subject=entry.subject,
            topic=entry.topic,
            chapter=entry.chapter,
            unit=entry.unit,
            description=entry.description,
            learning_outcomes=entry.learning_outcomes,
        )
        db.add(s)
        created.append(s)
    db.commit()
    for s in created:
        db.refresh(s)
    return [_response(s) for s in created]


@router.put("/{syllabus_id}", response_model=SyllabusResponse)
def update_syllabus(
    syllabus_id: int,
    body: SyllabusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    s = db.query(Syllabus).filter(Syllabus.id == syllabus_id).first()
    if not s:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Syllabus entry not found")
    if current_user.role != "admin" and s.teacher_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    update_data = body.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(s, field, value)
    db.commit()
    db.refresh(s)
    return _response(s)


@router.delete("/{syllabus_id}")
def delete_syllabus(
    syllabus_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    s = db.query(Syllabus).filter(Syllabus.id == syllabus_id).first()
    if not s:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Syllabus entry not found")
    if current_user.role != "admin" and s.teacher_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    s.is_active = False
    db.commit()
    return {"message": "Syllabus entry deactivated successfully"}
