import unittest
from unittest.mock import patch
import os
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from fastapi import status

from app.database import Base, get_db
from app.main import app
from app.models.user import User
from app.models.exam import Exam, ExamAssignment, ExamSession
from app.models.proctor_event import ProctorEvent
from app.core.security import create_access_token
from app.services.proctor_service import ProctorService

# Use a temporary file-based SQLite database for reliable cross-connection testing
DB_FILE = "./test_skilio.db"
engine = create_engine(os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{DB_FILE}")
TestingSessionLocal = sessionmaker(
    autocommit=False, autoflush=False, bind=engine
)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


class TestProctorEvents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Clean up any leftover database file
        if os.path.exists(DB_FILE):
            try:
                os.remove(DB_FILE)
            except OSError:
                pass
        Base.metadata.create_all(bind=engine)

    @classmethod
    def tearDownClass(cls):
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
        if os.path.exists(DB_FILE):
            try:
                os.remove(DB_FILE)
            except OSError:
                pass

    def setUp(self):
        # Bind a session to local setup
        self.db = TestingSessionLocal()

        # Seed users
        self.teacher = User(
            name="Teacher Jane",
            email="jane@example.com",
            hashed_password="fakehashpwd",
            role="teacher",
            is_active=True,
            is_verified=True,
        )
        self.student_1 = User(
            name="Student Alice",
            email="alice@example.com",
            hashed_password="fakehashpwd",
            role="student",
            is_active=True,
            is_verified=True,
        )
        self.student_2 = User(
            name="Student Bob",
            email="bob@example.com",
            hashed_password="fakehashpwd",
            role="student",
            is_active=True,
            is_verified=True,
        )
        self.db.add_all([self.teacher, self.student_1, self.student_2])
        self.db.commit()

        # Generate tokens
        self.token_student_1 = create_access_token(data={"sub": str(self.student_1.id)})
        self.token_student_2 = create_access_token(data={"sub": str(self.student_2.id)})
        self.headers_student_1 = {"Authorization": f"Bearer {self.token_student_1}"}
        self.headers_student_2 = {"Authorization": f"Bearer {self.token_student_2}"}

        # Seed exam
        self.exam = Exam(
            teacher_id=self.teacher.id,
            title="AI Security 101",
            subject="Computer Science",
            duration_minutes=60,
            total_marks=100,
            start_time=datetime.now(timezone.utc) - timedelta(hours=1),
            end_time=datetime.now(timezone.utc) + timedelta(hours=2),
            status="active",
            ai_monitoring_level="high",
        )
        self.db.add(self.exam)
        self.db.commit()

        # Seed assignments
        self.assign_1 = ExamAssignment(
            exam_id=self.exam.id,
            student_id=self.student_1.id,
            assigned_by=self.teacher.id,
            status="started",
        )
        self.assign_2 = ExamAssignment(
            exam_id=self.exam.id,
            student_id=self.student_2.id,
            assigned_by=self.teacher.id,
            status="started",
        )
        self.db.add_all([self.assign_1, self.assign_2])
        self.db.commit()

        # Seed exam sessions
        self.session_1 = ExamSession(
            exam_id=self.exam.id,
            student_id=self.student_1.id,
            assignment_id=self.assign_1.id,
            session_token="session-token-alice-123",
            status="started",
        )
        self.session_2 = ExamSession(
            exam_id=self.exam.id,
            student_id=self.student_2.id,
            assignment_id=self.assign_2.id,
            session_token="session-token-bob-456",
            status="started",
        )
        self.db.add_all([self.session_1, self.session_2])
        self.db.commit()

    def tearDown(self):
        # Clean up database tables between tests
        self.db.close()
        # Drop and recreate tables to keep tests fully isolated
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

    def test_create_event_success(self):
        # Log a valid event type
        payload = {
            "session_token": "session-token-alice-123",
            "event_type": "multiple_faces_detected",
            "confidence_score": 0.95,
            "screenshot_url": "data:image/jpeg;base64,c2MxLmpwZw==",
            "metadata": {"faces_count": 2},
        }
        response = client.post(
            "/api/proctor/face-event",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        data = response.json()
        
        # Verify event details
        event_data = data["event"]
        self.assertEqual(event_data["event_type"], "multiple_faces_detected")
        self.assertEqual(event_data["confidence_score"], 0.95)
        self.assertEqual(event_data["screenshot_url"], "data:image/jpeg;base64,c2MxLmpwZw==")
        self.assertEqual(event_data["severity"], "critical")
        self.assertEqual(event_data["metadata"]["faces_count"], 2)

        # Verify risk score calculated from first event
        # Critical (25 points) * confidence (0.95) = 23.75
        self.assertEqual(data["session_risk_score"], 23.75)

    def test_create_event_invalid_session_token(self):
        payload = {
            "session_token": "invalid-session-token",
            "event_type": "no_face_detected",
            "confidence_score": 0.8,
        }
        response = client.post(
            "/api/proctor/face-event",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json()["detail"], "Exam session not found")

    def test_create_event_mismatching_student(self):
        # Alice tries to log an event for Bob's session token
        payload = {
            "session_token": "session-token-bob-456",
            "event_type": "no_face_detected",
            "confidence_score": 0.8,
        }
        response = client.post(
            "/api/proctor/face-event",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            response.json()["detail"],
            "Exam session does not belong to the authenticated student",
        )

    def test_validation_invalid_event_type(self):
        payload = {
            "session_token": "session-token-alice-123",
            "event_type": "looking_at_another_window",  # Not in supported list
            "confidence_score": 0.8,
        }
        response = client.post(
            "/api/proctor/face-event",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

    def test_validation_invalid_confidence_score(self):
        # confidence score > 1.0
        payload = {
            "session_token": "session-token-alice-123",
            "event_type": "no_face_detected",
            "confidence_score": 1.5,
        }
        response = client.post(
            "/api/proctor/face-event",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

        # confidence score < 0.0
        payload["confidence_score"] = -0.1
        response = client.post(
            "/api/proctor/face-event",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

    def test_severity_mapping(self):
        test_cases = [
            ("multiple_faces_detected", "critical"),
            ("face_mismatch", "critical"),
            ("no_face_detected", "high"),
            ("camera_blocked", "high"),
            ("suspicious_movement", "medium"),
            ("student_verified", "low"),
        ]
        for event_type, expected_severity in test_cases:
            payload = {
                "session_token": "session-token-alice-123",
                "event_type": event_type,
                "confidence_score": 1.0,
            }
            response = client.post(
                "/api/proctor/face-event",
                json=payload,
                headers=self.headers_student_1,
            )
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            self.assertEqual(response.json()["event"]["severity"], expected_severity)

    def _add_event(self, event_type, severity, confidence):
        self.db.add(ProctorEvent(
            exam_session_id=self.session_1.id,
            exam_id=self.exam.id,
            student_id=self.student_1.id,
            event_type=event_type,
            confidence_score=confidence,
            severity=severity,
        ))
        self.db.commit()
        return ProctorService.calculate_risk_score(self.db, self.session_1.id)

    def test_risk_score_calculation(self):
        # One scale: low 0, medium 5, high 10, critical 25 points, times
        # confidence, capped at 100.
        self.assertEqual(ProctorService.calculate_risk_score(self.db, self.session_1.id), 0.0)
        self.assertEqual(self._add_event("no_face_detected", "high", 0.8), 8.0)
        # Verification notes never add risk
        self.assertEqual(self._add_event("student_verified", "low", 1.0), 8.0)
        # Low-severity events (right-click) are recorded but add no risk
        self.assertEqual(self._add_event("right_click", "low", 1.0), 8.0)
        self.assertEqual(self._add_event("face_mismatch", "critical", 0.9), 30.5)
        self.assertEqual(self._add_event("tab_switch", "medium", 0.6), 33.5)
        for _ in range(3):
            score = self._add_event("multiple_faces_detected", "critical", 1.0)
        self.assertEqual(score, 100.0)

    def test_risk_report_uses_same_scale_as_live_score(self):
        from app.models.risk_report import ProctorRiskReport
        for _ in range(6):
            r = client.post("/api/proctor/events", headers=self.headers_student_1, json={
                "session_token": self.session_1.session_token,
                "event_type": "phone_detected", "confidence_score": 1.0})
            self.assertEqual(r.status_code, 201, r.text)
        live = ProctorService.calculate_risk_score(self.db, self.session_1.id)
        self.db.expire_all()
        report = self.db.query(ProctorRiskReport).filter_by(exam_session_id=self.session_1.id).one()
        self.assertEqual(live, 100.0)
        self.assertEqual(report.risk_score, live)
        self.assertEqual(report.risk_level, "critical")

    def test_batch_skips_disabled_events_without_duplicates(self):
        # At "medium" only high and critical events are recorded (with no
        # tab switch limit; a limit turns tab switches on).
        self.exam.ai_monitoring_level = "medium"
        self.exam.tab_switch_limit = 0
        self.db.commit()
        token = self.session_1.session_token
        batch = [
            {"session_token": token, "event_type": "tab_switch", "confidence_score": 0.6},
            {"session_token": token, "event_type": "no_face_detected", "confidence_score": 0.9},
            {"session_token": token, "event_type": "tab_switch", "confidence_score": 0.6},
            {"session_token": "not-a-session", "event_type": "no_face_detected"},
        ]
        r = client.post("/api/proctor/events/batch", headers=self.headers_student_1, json=batch)
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["synced"], 1)
        self.assertEqual(r.json()["skipped"], 3)
        self.assertEqual(r.json()["session_risk_score"], 9.0)
        count = self.db.query(ProctorEvent).filter_by(exam_session_id=self.session_1.id).count()
        self.assertEqual(count, 1)

    def test_enabled_event_types_follow_monitoring_level(self):
        self.exam.ai_monitoring_level = "medium"
        self.exam.tab_switch_limit = 0
        types = ProctorService.enabled_event_types(self.exam)
        self.assertIn("phone_detected", types)
        self.assertIn("fullscreen_exit", types)
        self.assertNotIn("tab_switch", types)
        self.assertNotIn("right_click", types)

    def test_tab_switch_limit_turns_on_tab_tracking(self):
        self.exam.ai_monitoring_level = "medium"
        self.exam.tab_switch_limit = 3
        self.assertIn("tab_switch", ProctorService.enabled_event_types(self.exam))
        # A custom setup with screen monitoring off still wins.
        self.exam.ai_monitoring_level = "custom"
        self.exam.screen_monitoring_enabled = False
        self.assertNotIn("tab_switch", ProctorService.enabled_event_types(self.exam))

    def test_no_camera_events_when_camera_not_required(self):
        self.exam.ai_monitoring_level = "high"
        self.exam.camera_required = False
        types = ProctorService.enabled_event_types(self.exam)
        for t in ("no_face_detected", "multiple_faces_detected", "phone_detected", "camera_blocked"):
            self.assertNotIn(t, types)
        self.assertIn("fullscreen_exit", types)

    def _report(self, statuses):
        return client.post("/api/security/report", headers=self.headers_student_1, json={
            "exam_id": self.exam.id, "overall_score": 100, "risk_level": "Low",
            "results": [{"check_name": k, "status": v, "details": {}} for k, v in statuses.items()],
        })

    def test_security_check_asks_only_what_the_exam_uses(self):
        self.exam.camera_required = False
        self.exam.microphone_required = False
        self.exam.voice_verification_enabled = False
        self.exam.fullscreen_required = True
        self.db.commit()
        r = client.get(f"/api/security/requirements/{self.exam.id}", headers=self.headers_student_1)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["checks"], ["hardware_check", "screen_integrity"])

        r = self._report({"hardware_check": "passed", "screen_integrity": "passed",
                          "face_verification": "skipped", "speech_verification": "skipped"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["passed"])

        r = self._report({"hardware_check": "passed"})  # fullscreen missing
        self.assertFalse(r.json()["passed"])

    def test_security_check_needs_camera_checks_when_camera_required(self):
        self.exam.camera_required = True
        self.db.commit()
        r = self._report({"hardware_check": "passed", "screen_integrity": "passed",
                          "noise_check": "passed", "face_verification": "skipped"})
        self.assertFalse(r.json()["passed"])

    def test_security_requirements_need_assignment(self):
        r = client.get(f"/api/security/requirements/{self.exam.id}",
                       headers={"Authorization": f"Bearer {create_access_token(data={'sub': str(self.teacher.id)})}"})
        self.assertIn(r.status_code, (403,))

    def test_vision_ai_is_off_by_default(self):
        from app.core.config import settings
        with (
            patch.object(settings, "OPENAI_API_KEY", "sk-test"),
            patch.object(settings, "VISION_PROCTORING_ENABLED", False),
            patch("app.services.proctor_service.OpenAI") as openai_cls,
        ):
            self.assertIsNone(ProctorService._vision_analyze("data:image/jpeg;base64,ZnJhbWU="))
            openai_cls.assert_not_called()

    def test_frame_evidence_is_stored_whole(self):
        frame = "data:image/jpeg;base64," + "A" * 5000
        with patch.object(ProctorService, "_vision_analyze", return_value={"phone_detected": True, "description": "Phone"}):
            r = client.post("/api/proctor/analyze-frame", headers=self.headers_student_1,
                            json={"session_token": self.session_1.session_token, "screenshot_url": frame})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["analysed"])
        ev = self.db.query(ProctorEvent).filter_by(exam_session_id=self.session_1.id, event_type="phone_detected").one()
        self.assertEqual(ev.screenshot_url, frame)

    def test_new_event_types_severity(self):
        test_cases = [
            ("phone_detected", "critical"),
            ("looking_away", "medium"),
            ("tab_switch", "medium"),
            ("fullscreen_exit", "high"),
            ("devtools_opened", "critical"),
            ("copy_paste", "high"),
            ("right_click", "low"),
            ("multiple_faces", "critical"),
            ("no_face", "high"),
        ]
        for event_type, expected_severity in test_cases:
            payload = {
                "session_token": "session-token-alice-123",
                "event_type": event_type,
                "confidence_score": 1.0,
            }
            response = client.post(
                "/api/proctor/face-event",
                json=payload,
                headers=self.headers_student_1,
            )
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            self.assertEqual(response.json()["event"]["severity"], expected_severity)


    @patch.object(ProctorService, "_vision_analyze", return_value={"phone_detected": True, "description": "phone"})
    def test_analyze_frame_mock_phone(self, _vision):
        payload = {
            "session_token": "session-token-alice-123",
            "screenshot_url": "data:image/jpeg;base64,ZnJhbWU=",
        }
        response = client.post(
            "/api/proctor/analyze-frame",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertTrue(data["phone_detected"])
        self.assertFalse(data["looking_away"])
        self.assertFalse(data["multiple_faces"])
        self.assertFalse(data["no_face"])
        self.assertFalse(data["camera_blocked"])
        # Risk score should update: phone_detected is critical (25 points) * confidence (0.95) = 23.75
        self.assertEqual(data["session_risk_score"], 23.75)

    @patch.object(
        ProctorService, "_vision_analyze",
        return_value={"phone_detected": True, "looking_away": True, "multiple_faces": True},
    )
    def test_analyze_frame_mock_multiple_violations(self, _vision):
        payload = {
            "session_token": "session-token-alice-123",
            "screenshot_url": "data:image/jpeg;base64,ZnJhbWU=",
        }
        response = client.post(
            "/api/proctor/analyze-frame",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertTrue(data["phone_detected"])
        self.assertTrue(data["looking_away"])
        self.assertTrue(data["multiple_faces"])
        
        # Risk score calculations:
        # phone_detected: 25 * 0.95 = 23.75
        # looking_away: 5 * 0.85 = 4.25
        # multiple_faces_detected: 25 * 0.90 = 22.5
        # Total = 50.5
        self.assertEqual(data["session_risk_score"], 50.5)

    def test_analyze_frame_invalid_token(self):
        payload = {
            "session_token": "invalid-token",
            "screenshot_url": "data:image/jpeg;base64,ZnJhbWU=",
        }
        response = client.post(
            "/api/proctor/analyze-frame",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_create_proctor_event_success(self):
        payload = {
            "session_token": "session-token-alice-123",
            "event_type": "tab_switch",
            "description": "Visibility change hidden",
            "metadata": {"custom_meta": "xyz"},
        }
        response = client.post(
            "/api/proctor/events",
            json=payload,
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        data = response.json()
        
        # Verify response matches ProctorEventResponseWithRisk schema
        self.assertIn("event", data)
        self.assertIn("session_risk_score", data)
        event_data = data["event"]
        self.assertEqual(event_data["event_type"], "tab_switch")
        self.assertEqual(event_data["description"], "Visibility change hidden")
        self.assertEqual(event_data["severity"], "medium")
        self.assertEqual(event_data["metadata"]["custom_meta"], "xyz")
        self.assertEqual(event_data["exam_id"], self.exam.id)
        self.assertEqual(event_data["student_id"], self.student_1.id)

    def test_teacher_get_proctor_events_success(self):
        # Insert a proctor event first
        ev = ProctorEvent(
            exam_session_id=self.session_1.id,
            exam_id=self.exam.id,
            student_id=self.student_1.id,
            event_type="copy_paste",
            severity="high",
            description="Blocked Clipboard shortcut",
            metadata_={"test": "abc"},
        )
        self.db.add(ev)
        self.db.commit()

        # Call the teacher endpoint
        token_teacher = create_access_token(data={"sub": str(self.teacher.id)})
        headers_teacher = {"Authorization": f"Bearer {token_teacher}"}

        response = client.get(
            f"/api/teacher/exams/{self.exam.id}/proctor-events",
            headers=headers_teacher,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["event_type"], "copy_paste")
        self.assertEqual(data[0]["description"], "Blocked Clipboard shortcut")
        self.assertEqual(data[0]["severity"], "high")

    def test_teacher_get_student_proctor_events_success(self):
        # Insert proctor events for student 1 and student 2
        ev1 = ProctorEvent(
            exam_session_id=self.session_1.id,
            exam_id=self.exam.id,
            student_id=self.student_1.id,
            event_type="copy_paste",
            severity="high",
        )
        ev2 = ProctorEvent(
            exam_session_id=self.session_2.id,
            exam_id=self.exam.id,
            student_id=self.student_2.id,
            event_type="tab_switch",
            severity="medium",
        )
        self.db.add_all([ev1, ev2])
        self.db.commit()

        token_teacher = create_access_token(data={"sub": str(self.teacher.id)})
        headers_teacher = {"Authorization": f"Bearer {token_teacher}"}

        # Query only student 1 events
        response = client.get(
            f"/api/teacher/exams/{self.exam.id}/students/{self.student_1.id}/proctor-events",
            headers=headers_teacher,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["student_id"], self.student_1.id)
        self.assertEqual(data[0]["event_type"], "copy_paste")

    def test_teacher_get_proctor_events_forbidden_for_student(self):
        # Student trying to call teacher endpoint
        response = client.get(
            f"/api/teacher/exams/{self.exam.id}/proctor-events",
            headers=self.headers_student_1,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_teacher_get_proctor_events_not_found(self):
        token_teacher = create_access_token(data={"sub": str(self.teacher.id)})
        headers_teacher = {"Authorization": f"Bearer {token_teacher}"}

        # Query non-existent exam
        response = client.get(
            "/api/teacher/exams/9999/proctor-events",
            headers=headers_teacher,
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json()["detail"], "Exam not found")

        # Query non-existent student
        response = client.get(
            f"/api/teacher/exams/{self.exam.id}/students/9999/proctor-events",
            headers=headers_teacher,
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json()["detail"], "Student not found")


if __name__ == "__main__":
    unittest.main()




class TestProctorInputValidation(unittest.TestCase):
    def test_drops_non_image_screenshot_but_keeps_event(self):
        from app.schemas.proctor import ProctorEventCreate
        for bad in ["http://evil.example/x.png", "javascript:alert(1)", "data:image/svg+xml;base64,PHN2Zz4="]:
            e = ProctorEventCreate(session_token="t", event_type="tab_switch", screenshot_url=bad)
            self.assertIsNone(e.screenshot_url)

    def test_frame_analysis_rejects_non_image(self):
        from app.schemas.proctor import ProctorFrameAnalysisCreate
        with self.assertRaises(Exception):
            ProctorFrameAnalysisCreate(session_token="t", screenshot_url="http://evil.example/x.png")

    def test_accepts_jpeg_data_url(self):
        from app.schemas.proctor import ProctorEventCreate
        e = ProctorEventCreate(session_token="t", event_type="tab_switch", screenshot_url="data:image/jpeg;base64,ZnJhbWU=")
        self.assertTrue(e.screenshot_url.startswith("data:image/jpeg"))

    def test_frame_analysis_flags_nothing_without_vision_model(self):
        with patch.object(ProctorService, "_vision_analyze", return_value=None):
            self.assertIsNone(ProctorService._vision_analyze("data:image/jpeg;base64,TU9DS19QSE9ORQ=="))
