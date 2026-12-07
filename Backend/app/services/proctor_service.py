import json
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from openai import OpenAI

from app.core.config import settings
from app.models.exam import Exam, ExamSession
from app.models.proctor_event import ProctorEvent
from app.models.user import User
from app.schemas.proctor import ProctorEventCreate
from app.services.risk_service import ProctorRiskService, compute_risk_score

SEVERITY_MAP = {
    "multiple_faces_detected": "critical",
    "multiple_faces": "critical",
    "face_mismatch": "critical",
    "no_face_detected": "high",
    "no_face": "high",
    "camera_blocked": "high",
    "suspicious_movement": "medium",
    "student_verified": "low",
    "phone_detected": "critical",
    "looking_away": "medium",
    "tab_switch": "medium",
    "window_blur": "medium",
    "fullscreen_exit": "high",
    "devtools_opened": "critical",
    "copy_paste": "high",
    "right_click": "low",
}


class ProctorService:
    @staticmethod
    def _is_event_enabled(exam: Exam, event_type: str) -> bool:
        level = exam.ai_monitoring_level

        face_events = {"no_face_detected", "no_face", "looking_away", "face_mismatch", "student_verified", "camera_blocked"}
        multi_person_events = {"multiple_faces_detected", "multiple_faces"}
        phone_events = {"phone_detected"}
        voice_events = set()
        screen_events = {"tab_switch", "window_blur", "fullscreen_exit", "devtools_opened", "copy_paste", "right_click"}

        severity = SEVERITY_MAP.get(event_type, "low")

        # With the camera switched off for this exam there is nothing to
        # judge these events on; recording them only raised the risk score.
        camera_events = face_events | multi_person_events | phone_events
        if event_type in camera_events and not exam.camera_required:
            return False

        # The teacher's tab switch limit is its own setting. Tab switches are
        # "medium" severity, so at the default level they were never
        # recorded and the limit did nothing. A limit above 0 turns them on
        # (unless a custom setup switched screen monitoring off).
        if event_type in ("tab_switch", "window_blur") and (exam.tab_switch_limit or 0) > 0:
            return exam.screen_monitoring_enabled if level == "custom" else True

        if level == "low":
            return severity == "critical"
        elif level == "medium":
            return severity in ("critical", "high")
        elif level == "high":
            return True
        elif level == "custom":
            if event_type in face_events:
                return exam.face_detection_enabled
            elif event_type in multi_person_events:
                return exam.multiple_person_detection_enabled
            elif event_type in phone_events:
                return exam.phone_detection_enabled
            elif event_type in voice_events:
                return exam.voice_monitoring_enabled
            elif event_type in screen_events:
                return exam.screen_monitoring_enabled
            return True
        return True

    @staticmethod
    def _build_event(db: Session, data: ProctorEventCreate, user: User) -> ProctorEvent:
        """Validate one event and return it unsaved. Raises HTTPException."""
        session = db.query(ExamSession).filter(
            ExamSession.session_token == data.session_token
        ).first()
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Exam session not found",
            )

        # The student must own the session
        if session.student_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Exam session does not belong to the authenticated student",
            )

        # Reject event types the exam's monitoring level does not cover
        exam = db.query(Exam).filter(Exam.id == session.exam_id).first()
        if not ProctorService._is_event_enabled(exam, data.event_type):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Event type '{data.event_type}' is not enabled for this exam based on its monitoring configuration.",
            )

        return ProctorEvent(
            exam_session_id=session.id,
            exam_id=session.exam_id,
            student_id=session.student_id,
            event_type=data.event_type,
            confidence_score=data.confidence_score,
            screenshot_url=data.screenshot_url,
            severity=SEVERITY_MAP.get(data.event_type, "low"),
            description=data.description,
            metadata_=data.metadata,
        )

    @staticmethod
    def create_event(db: Session, data: ProctorEventCreate, user: User) -> ProctorEvent:
        event = ProctorService._build_event(db, data, user)
        db.add(event)
        db.commit()
        db.refresh(event)

        ProctorRiskService.update_risk_report(db, event.exam_session_id)

        return event

    @staticmethod
    def create_events_batch(db: Session, items: list[ProctorEventCreate], user: User) -> dict:
        """Save a batch of buffered events in one transaction.

        Events that can never be accepted (disabled type, unknown session)
        are skipped, not raised: a raise used to fail the request after the
        earlier events were already saved, and the client then re-sent and
        re-saved them every few seconds.
        """
        saved: list[ProctorEvent] = []
        skipped = 0
        for item in items:
            try:
                event = ProctorService._build_event(db, item, user)
            except HTTPException:
                skipped += 1
                continue
            db.add(event)
            saved.append(event)

        if saved:
            db.commit()
            for session_id in {e.exam_session_id for e in saved}:
                ProctorRiskService.update_risk_report(db, session_id)

        risk = ProctorService.calculate_risk_score(db, saved[0].exam_session_id) if saved else 0.0
        return {"synced": len(saved), "skipped": skipped, "session_risk_score": risk}

    @staticmethod
    def enabled_event_types(exam: Exam) -> list[str]:
        """Event types this exam records, so the client can mirror the server."""
        return sorted(t for t in SEVERITY_MAP if ProctorService._is_event_enabled(exam, t))

    @staticmethod
    def calculate_risk_score(db: Session, session_id: int) -> float:
        events = db.query(ProctorEvent).filter(
            ProctorEvent.exam_session_id == session_id
        ).all()
        return compute_risk_score(events)

    @staticmethod
    def _vision_analyze(screenshot_url: str) -> dict | None:
        """Ask the vision model about one webcam frame. Returns None when no
        model is configured or the call fails. Tests patch this method."""
        if not settings.VISION_PROCTORING_ENABLED or not settings.OPENAI_API_KEY:
            return None
        system_prompt = (
            "You are an AI proctor monitoring an online exam. "
            "Analyze the student's webcam frame and identify any cheating or suspicious behavior. "
            "You MUST respond ONLY with a JSON object containing the following keys:\n"
            "- phone_detected: true/false (if the student is using, holding, or looking at a mobile phone or secondary device)\n"
            "- looking_away: true/false (if the student is clearly looking away from the screen, e.g. down at a desk, far left, or far right)\n"
            "- multiple_faces: true/false (if more than one person is visible)\n"
            "- no_face: true/false (if no human face is visible or camera is empty)\n"
            "- camera_blocked: true/false (if the camera is covered, blocked, or completely dark)\n"
            "- description: a short string describing what you observe (e.g., 'Everything normal', 'Student is holding a smartphone', or 'No face in frame')\n"
        )
        try:
            client = OpenAI(api_key=settings.OPENAI_API_KEY, timeout=15.0, max_retries=0)
            response = client.chat.completions.create(
                model=settings.OPENAI_MODEL,
                response_format={"type": "json_object"},
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": system_prompt},
                            {"type": "image_url", "image_url": {"url": screenshot_url}},
                        ],
                    }
                ],
                max_tokens=150,
            )
            return json.loads(response.choices[0].message.content)
        except Exception:
            return None

    @staticmethod
    def analyze_screenshot_frame(
        db: Session, session_token: str, screenshot_url: str, user: User
    ) -> dict:
        # 1. Verify session
        session = db.query(ExamSession).filter(
            ExamSession.session_token == session_token
        ).first()
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Exam session not found",
            )

        if session.student_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Exam session does not belong to the authenticated student",
            )

        # 2. Analyse the frame. Without a vision model nothing is flagged.
        phone_detected = looking_away = multiple_faces = no_face = camera_blocked = False
        description = "Vision AI is off; frame not analysed."
        result = ProctorService._vision_analyze(screenshot_url)
        analysed = result is not None
        if analysed:
            phone_detected = bool(result.get("phone_detected", False))
            looking_away = bool(result.get("looking_away", False))
            multiple_faces = bool(result.get("multiple_faces", False))
            no_face = bool(result.get("no_face", False))
            camera_blocked = bool(result.get("camera_blocked", False))
            description = str(result.get("description", "Analyzed via Vision AI"))

        # 4. Load exam config and filter violations by monitoring level
        exam = db.query(Exam).filter(Exam.id == session.exam_id).first()
        raw_violations = []
        if phone_detected:
            raw_violations.append(("phone_detected", 0.95))
        if looking_away:
            raw_violations.append(("looking_away", 0.85))
        if multiple_faces:
            raw_violations.append(("multiple_faces_detected", 0.90))
        if no_face:
            raw_violations.append(("no_face_detected", 0.95))
        if camera_blocked:
            raw_violations.append(("camera_blocked", 0.95))

        detected_violations = []
        for event_type, conf in raw_violations:
            if ProctorService._is_event_enabled(exam, event_type):
                detected_violations.append((event_type, conf))

        for event_type, confidence in detected_violations:
            event = ProctorEvent(
                exam_session_id=session.id,
                exam_id=session.exam_id,
                student_id=session.student_id,
                event_type=event_type,
                confidence_score=confidence,
                screenshot_url=screenshot_url,
                severity=SEVERITY_MAP.get(event_type, "medium"),
                description=description,
                metadata_={"description": description, "vision_analyzed": True},
            )
            db.add(event)

        if detected_violations:
            db.commit()
            ProctorRiskService.update_risk_report(db, session.id)

        # 5. Return latest risk score (filtered by enabled event types)
        risk_score = ProctorService.calculate_risk_score(db, session.id)
        enabled_events = {t for t, _ in detected_violations}

        return {
            "phone_detected": phone_detected and "phone_detected" in enabled_events,
            "looking_away": looking_away and any(e.startswith("look") for e in enabled_events),
            "multiple_faces": multiple_faces and any(e.startswith("multiple") for e in enabled_events),
            "no_face": no_face and any(e.startswith("no_face") for e in enabled_events),
            "camera_blocked": camera_blocked and "camera_blocked" in enabled_events,
            "description": description,
            "session_risk_score": risk_score,
            "analysed": analysed,
        }


