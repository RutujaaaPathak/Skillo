"""Live camera and microphone from students to the teacher.

Video and sound go straight from the student's browser to the teacher's
(WebRTC), or through a TURN relay when their networks block that. This server
only passes the short setup messages between them over a WebSocket, so it
never handles the media itself:

    teacher  -> {"type": "watch", "student_id"}        asks a student's page to share
    student  -> {"type": "offer", "watcher", "sdp"}    the student's page offers its camera
    teacher  -> {"type": "answer", "student_id", "sdp"}
    both     -> {"type": "ice", ...}                   network routes
    teacher  -> {"type": "stop", "student_id"}
    student  -> {"type": "unavailable", "watcher", "reason"}

The server adds "ice_servers" to every watch and offer: how that browser finds
a route, with a relay login made for this one connection.

The teacher's page is told which students are connected ("online" /
"offline"). The first message on a socket must be {"type": "auth", "token",
...}: a student adds their exam "session_token", a teacher the "exam_id".
Connections live in this process, so run one server process (or add a shared
message bus) when deploying.

A teacher can also save a snapshot from the live picture as evidence.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import require_teacher_or_admin
from app.core.dependencies import account_block
from app.core.security import decode_access_token
from app.database import db_session, get_db
from app.models.exam import Exam, ExamSession
from app.models.proctor_event import ProctorEvent
from app.models.user import User
from app.schemas.proctor import _check_screenshot

router = APIRouter(prefix="/live", tags=["Live video"])
snapshot_router = APIRouter(prefix="/teacher/live", tags=["Live video"])

AUTH_TIMEOUT_S = 10
MAX_MESSAGE_CHARS = 64_000  # an SDP offer is a few KB
OPEN = ("downloaded", "started")
RELAY_LOGIN_SECONDS = 12 * 3600  # longer than any exam, so a long watch is never cut off
FROM_TEACHER = {"watch", "answer", "ice", "stop"}
FROM_STUDENT = {"offer", "ice", "unavailable", "sharing"}


def ice_servers(user_id: int) -> list[dict]:
    """coturn accepts this login without knowing the user: the name holds the
    time it ends, and the password proves that we wrote it (use-auth-secret)."""
    if not settings.TURN_URLS:
        return [{"urls": "stun:stun.l.google.com:19302"}]
    username = f"{int(time.time()) + RELAY_LOGIN_SECONDS}:{user_id}"
    digest = hmac.new(settings.TURN_SECRET.encode(), username.encode(), hashlib.sha1).digest()
    return [{"urls": settings.TURN_URLS, "username": username, "credential": base64.b64encode(digest).decode()}]


class Hub:
    """Who is connected: students by (exam, student), teachers by connection id."""

    def __init__(self):
        self.students: dict[tuple[int, int], WebSocket] = {}
        self.teachers: dict[str, tuple[int, int, WebSocket]] = {}  # exam, teacher, socket

    def online(self, exam_id: int) -> list[int]:
        return sorted(sid for (eid, sid) in self.students if eid == exam_id)

    async def send(self, ws: WebSocket, message: dict) -> None:
        try:
            await ws.send_text(json.dumps(message))
        except Exception:
            pass  # the other side has gone; its own handler cleans up

    async def to_teachers(self, exam_id: int, message: dict) -> None:
        for eid, _tid, ws in list(self.teachers.values()):
            if eid == exam_id:
                await self.send(ws, message)


hub = Hub()


def _user(db: Session, token: str | None) -> User | None:
    payload = decode_access_token(token or "")
    if not payload or payload.get("purpose") or payload.get("sub") is None:
        return None
    user = db.query(User).filter(User.id == int(payload["sub"])).first()
    return user if user and user.is_active and not account_block(user) else None


def _json(raw: str) -> dict | None:
    if len(raw) > MAX_MESSAGE_CHARS:
        return None
    try:
        msg = json.loads(raw)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) else None


def _sign_in(db: Session, auth: dict) -> tuple[User | None, int | None, str]:
    """Who is calling, the exam they may join, and what to tell them if none."""
    user = _user(db, auth.get("token")) if auth.get("type") == "auth" else None
    if user is None:
        return None, None, "Sign in again."
    if user.role == "student":
        session = db.query(ExamSession).filter(ExamSession.session_token == str(auth.get("session_token") or "")).first()
        if not session or session.student_id != user.id or session.status not in OPEN:
            return user, None, "No open exam paper."
        return user, session.exam_id, ""
    try:
        exam_id = int(auth.get("exam_id"))
    except (TypeError, ValueError):
        exam_id = -1
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if user.role not in ("teacher", "admin") or not exam or (user.role != "admin" and exam.teacher_id != user.id):
        return user, None, "You can only watch your own exams."
    return user, exam_id, ""


@router.websocket("/ws")
async def live_socket(ws: WebSocket):
    await ws.accept()
    try:
        auth = _json(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT_S))
    except asyncio.TimeoutError:
        await ws.close(code=4401)
        return
    except WebSocketDisconnect:
        return
    # Only for signing in: a connection must not be held for the whole exam, and
    # waiting for the database here must not stop everyone else.
    async with db_session() as db:
        user, exam_id, problem = await run_in_threadpool(_sign_in, db, auth or {})
        user_id, role = (user.id, user.role) if user else (None, None)
    if problem:
        await hub.send(ws, {"type": "error", "detail": problem})
        await ws.close(code=4403 if user_id else 4401)
    elif role == "student":
        await _student_loop(ws, exam_id, user_id)
    else:
        await _teacher_loop(ws, exam_id, user_id)


async def _student_loop(ws: WebSocket, exam_id: int, student_id: int) -> None:
    key = (exam_id, student_id)
    old = hub.students.get(key)
    hub.students[key] = ws
    if old is not None:  # the same paper opened again (reload, second tab)
        await hub.send(old, {"type": "replaced"})
        try:
            await old.close(code=4409)
        except Exception:
            pass
    await hub.send(ws, {"type": "ready"})
    await hub.to_teachers(exam_id, {"type": "online", "student_id": student_id})
    try:
        while True:
            msg = _json(await ws.receive_text())
            if not msg or msg.get("type") not in FROM_STUDENT:
                continue
            target = hub.teachers.get(str(msg.get("watcher")))
            if target is None or target[0] != exam_id:
                continue
            msg["student_id"] = student_id
            if msg["type"] == "offer":
                msg["ice_servers"] = ice_servers(target[1])
            await hub.send(target[2], msg)
    except WebSocketDisconnect:
        pass
    finally:
        if hub.students.get(key) is ws:
            del hub.students[key]
            await hub.to_teachers(exam_id, {"type": "offline", "student_id": student_id})


async def _teacher_loop(ws: WebSocket, exam_id: int, teacher_id: int) -> None:
    conn_id = uuid.uuid4().hex
    hub.teachers[conn_id] = (exam_id, teacher_id, ws)
    await hub.send(ws, {"type": "hello", "online": hub.online(exam_id)})
    try:
        while True:
            msg = _json(await ws.receive_text())
            if not msg or msg.get("type") not in FROM_TEACHER:
                continue
            try:
                student_id = int(msg.get("student_id"))
            except (TypeError, ValueError):
                continue
            target = hub.students.get((exam_id, student_id))
            if target is None:
                await hub.send(ws, {"type": "offline", "student_id": student_id})
                continue
            msg["watcher"] = conn_id
            if msg["type"] == "watch":
                msg["ice_servers"] = ice_servers(student_id)
            await hub.send(target, msg)
    except WebSocketDisconnect:
        pass
    finally:
        hub.teachers.pop(conn_id, None)
        for (eid, _sid), sws in list(hub.students.items()):
            if eid == exam_id:
                await hub.send(sws, {"type": "stop", "watcher": conn_id})


# ── Snapshots taken by the teacher ──

class SnapshotIn(BaseModel):
    image: str
    note: str | None = Field(default=None, max_length=500)

    @field_validator("image")
    @classmethod
    def valid_image(cls, v):
        v = _check_screenshot(v)
        if not v:
            raise ValueError("Send the snapshot as an image")
        return v


@snapshot_router.post("/exams/{exam_id}/students/{student_id}/snapshot", status_code=status.HTTP_201_CREATED)
def save_snapshot(exam_id: int, student_id: int, data: SnapshotIn, db: Session = Depends(get_db),
                  user: User = Depends(require_teacher_or_admin)):
    """Keep a frame from the live picture as evidence. It is listed with the
    student's alerts but adds nothing to the risk score."""
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    if user.role != "admin" and exam.teacher_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only manage your own exams")
    session = (db.query(ExamSession).filter(ExamSession.exam_id == exam_id, ExamSession.student_id == student_id)
               .order_by(ExamSession.downloaded_at.desc(), ExamSession.id.desc()).first())
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This student has not opened the exam")
    event = ProctorEvent(
        exam_session_id=session.id, exam_id=exam_id, student_id=student_id, event_type="teacher_snapshot",
        severity="low", confidence_score=1.0, screenshot_url=data.image,
        description=data.note or "Snapshot taken by the teacher from the live camera",
        metadata_={"taken_by": user.id, "taken_at": datetime.now(timezone.utc).isoformat()},
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return {"id": event.id, "created_at": event.created_at}
