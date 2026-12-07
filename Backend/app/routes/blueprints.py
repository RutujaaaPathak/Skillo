"""Exam blueprints: the teacher says how many questions of each topic,
difficulty and type the paper needs (and the marks for each), and the
questions are picked from their bank. Questions that have not been in an
exam yet are picked first, so papers don't repeat. Patterns can be saved
and used again."""
import json
import random
from collections import Counter, defaultdict
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import require_teacher_or_admin
from app.database import get_db
from app.models.blueprint import ExamBlueprint
from app.models.exam import Exam, ExamQuestion
from app.models.question import Question
from app.models.user import User
from app.schemas.question import DIFFICULTIES, QUESTION_TYPES
from app.services.syllabus_parser import normalize

router = APIRouter(prefix="/teacher/blueprints", tags=["Blueprints"])

MAX_ROWS = 60
MAX_QUESTIONS = 500


# ── Schemas ──

class BlueprintRow(BaseModel):
    topic: str | None = None          # empty: any topic
    difficulty: str | None = None     # empty: any difficulty
    question_type: str | None = None  # empty: any type
    count: int = Field(1, ge=1, le=200)
    marks: int | None = Field(None, ge=1, le=100)  # empty: each question's own marks

    @field_validator("topic", "difficulty", "question_type", mode="before")
    @classmethod
    def blank_is_any(cls, v):
        if isinstance(v, str):
            v = v.strip()
        return v or None

    @field_validator("difficulty")
    @classmethod
    def known_difficulty(cls, v):
        if v is not None and v not in DIFFICULTIES:
            raise ValueError("Difficulty must be easy, medium or hard")
        return v

    @field_validator("question_type")
    @classmethod
    def known_type(cls, v):
        if v is not None and v not in QUESTION_TYPES:
            raise ValueError("Type must be mcq, short_answer or long_answer")
        return v


def _check_rows(rows: list[BlueprintRow]) -> list[BlueprintRow]:
    if not rows:
        raise ValueError("Add at least one row")
    if len(rows) > MAX_ROWS:
        raise ValueError(f"A blueprint can have at most {MAX_ROWS} rows")
    if sum(r.count for r in rows) > MAX_QUESTIONS:
        raise ValueError(f"A paper can have at most {MAX_QUESTIONS} questions")
    return rows


class PickRequest(BaseModel):
    subject: str | None = None
    rows: list[BlueprintRow]
    fresh_first: bool = True  # questions not yet used in an exam come first
    seed: int | None = None   # same seed and bank give the same paper

    @field_validator("rows")
    @classmethod
    def valid_rows(cls, v):
        return _check_rows(v)


class PickedQuestion(BaseModel):
    id: int
    row: int
    question_text: str
    subject: str
    topic: str
    difficulty: str
    question_type: str
    marks: int       # the marks it carries in this paper
    bank_marks: int  # the marks set on it in the bank
    times_used: int
    last_used: datetime | None = None


class PickedRow(BaseModel):
    row: int
    wanted: int
    picked: int
    available: int  # matching questions in the bank
    short: int


class PickResponse(BaseModel):
    rows: list[PickedRow]
    questions: list[PickedQuestion]
    total_questions: int
    total_marks: int
    reused: int  # picked questions already used in an earlier exam


class BankCount(BaseModel):
    topic: str
    difficulty: str
    question_type: str
    count: int


class BlueprintIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    subject: str | None = None
    rows: list[BlueprintRow]

    @field_validator("rows")
    @classmethod
    def valid_rows(cls, v):
        return _check_rows(v)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("Give the blueprint a name")
        return v


class BlueprintOut(BaseModel):
    id: int
    name: str
    subject: str | None = None
    rows: list[BlueprintRow]
    created_at: datetime
    updated_at: datetime | None = None


# ── Helpers ──

def _bank(db: Session, user: User, subject: str | None):
    q = db.query(Question).filter(Question.is_deleted == False)  # noqa: E712
    if user.role != "admin":
        q = q.filter(Question.teacher_id == user.id)
    if subject and subject.strip():
        q = q.filter(func.lower(func.trim(Question.subject)) == subject.strip().lower())
    return q


def _usage(db: Session, user: User, ids: list[int]) -> dict[int, tuple[int, datetime | None]]:
    """How many of the teacher's exams each question was in, and the latest one's date."""
    if not ids:
        return {}
    q = (db.query(ExamQuestion.question_id, func.count(func.distinct(ExamQuestion.exam_id)), func.max(Exam.start_time))
         .join(Exam, Exam.id == ExamQuestion.exam_id)
         .filter(ExamQuestion.question_id.in_(ids), Exam.status != "cancelled"))
    if user.role != "admin":
        q = q.filter(Exam.teacher_id == user.id)
    return {qid: (n, last) for qid, n, last in q.group_by(ExamQuestion.question_id).all()}


def _matches(row: BlueprintRow, q: Question) -> bool:
    if row.topic and normalize(q.topic) != normalize(row.topic):
        return False
    if row.difficulty and q.difficulty != row.difficulty:
        return False
    if row.question_type and q.question_type != row.question_type:
        return False
    return True


def _specificity(row: BlueprintRow) -> int:
    return sum(1 for v in (row.topic, row.difficulty, row.question_type) if v)


def _out(b: ExamBlueprint) -> BlueprintOut:
    try:
        rows = [BlueprintRow(**r) for r in json.loads(b.rows or "[]")]
    except (ValueError, TypeError):
        rows = []
    return BlueprintOut(id=b.id, name=b.name, subject=b.subject, rows=rows,
                        created_at=b.created_at, updated_at=b.updated_at)


# ── Routes ──

@router.get("/bank", response_model=list[BankCount])
def bank_counts(subject: str | None = Query(None), db: Session = Depends(get_db),
                user: User = Depends(require_teacher_or_admin)):
    """How many questions the bank has for each topic, difficulty and type."""
    counts = Counter((q.topic, q.difficulty, q.question_type) for q in _bank(db, user, subject).all())
    return [BankCount(topic=t, difficulty=d, question_type=k, count=n)
            for (t, d, k), n in sorted(counts.items(), key=lambda kv: (kv[0][0].lower(), kv[0][1], kv[0][2]))]


@router.post("/pick", response_model=PickResponse)
def pick(data: PickRequest, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    bank = _bank(db, user, data.subject).all()
    usage = _usage(db, user, [q.id for q in bank])
    rng = random.Random(data.seed)

    # Rows with the fewest matching questions choose first, so a broad
    # "any topic" row does not take the questions a narrow row needs.
    available = [sum(1 for q in bank if _matches(row, q)) for row in data.rows]
    order = sorted(range(len(data.rows)), key=lambda i: (available[i], -_specificity(data.rows[i]), i))
    taken: set[int] = set()
    chosen: dict[int, list[Question]] = defaultdict(list)
    for i in order:
        row = data.rows[i]
        pool = [q for q in bank if q.id not in taken and _matches(row, q)]
        rng.shuffle(pool)
        if data.fresh_first:
            pool.sort(key=lambda q: usage.get(q.id, (0, None))[0])  # stable: random within each use count
        chosen[i] = pool[:row.count]
        taken.update(q.id for q in chosen[i])

    rows, questions = [], []
    for i, row in enumerate(data.rows):
        got = chosen[i]
        rows.append(PickedRow(row=i, wanted=row.count, picked=len(got), available=available[i],
                              short=row.count - len(got)))
        for q in got:
            used, last = usage.get(q.id, (0, None))
            questions.append(PickedQuestion(
                id=q.id, row=i, question_text=q.question_text, subject=q.subject, topic=q.topic,
                difficulty=q.difficulty, question_type=q.question_type,
                marks=row.marks or q.marks or 1, bank_marks=q.marks or 1, times_used=used, last_used=last,
            ))
    return PickResponse(rows=rows, questions=questions, total_questions=len(questions),
                        total_marks=sum(q.marks for q in questions),
                        reused=sum(1 for q in questions if q.times_used))


@router.get("", response_model=list[BlueprintOut])
def list_blueprints(db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    items = (db.query(ExamBlueprint).filter(ExamBlueprint.teacher_id == user.id)
             .order_by(func.lower(ExamBlueprint.name)).all())
    return [_out(b) for b in items]


@router.post("", response_model=BlueprintOut, status_code=status.HTTP_201_CREATED)
def save_blueprint(data: BlueprintIn, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    """Saving under a name that is already used replaces that blueprint."""
    rows = json.dumps([r.model_dump() for r in data.rows])
    existing = (db.query(ExamBlueprint)
                .filter(ExamBlueprint.teacher_id == user.id, func.lower(ExamBlueprint.name) == data.name.lower())
                .first())
    if existing:
        existing.name, existing.subject, existing.rows = data.name, (data.subject or None), rows
        b = existing
    else:
        b = ExamBlueprint(teacher_id=user.id, name=data.name, subject=data.subject or None, rows=rows)
        db.add(b)
    db.commit()
    db.refresh(b)
    return _out(b)


@router.delete("/{blueprint_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_blueprint(blueprint_id: int, db: Session = Depends(get_db), user: User = Depends(require_teacher_or_admin)):
    b = db.query(ExamBlueprint).filter(ExamBlueprint.id == blueprint_id, ExamBlueprint.teacher_id == user.id).first()
    if not b:
        raise HTTPException(status_code=404, detail="Blueprint not found")
    db.delete(b)
    db.commit()
