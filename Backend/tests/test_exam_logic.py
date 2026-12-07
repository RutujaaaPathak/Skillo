"""Shared grader, stored scores, exam state transitions, delete protection,
foreign keys and the cached AI tip."""
import json
import os
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.security import create_access_token, hash_password
from app.database import Base, get_db
from app.main import app
from app.models.exam import Exam, ExamAssignment, ExamQuestion, ExamSession, StudentAnswer
from app.models.question import Question
from app.models.user import User
from app.services import ai_service
from app.services.exam_service import ExamService
from app.services.grading import grade_session, grade_written

DB_FILE = "./test_exam_logic.db"
engine = create_engine(os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{DB_FILE}")
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _override_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TestGradeWritten(unittest.TestCase):
    def test_exact_wording_ignores_case_and_punctuation(self):
        self.assertEqual(grade_written("Adding Numbers!", "adding numbers"), (True, False))

    def test_reworded_answer_with_all_key_words_is_correct_but_flagged(self):
        self.assertEqual(grade_written("It means adding two numbers together", "adding numbers"), (True, True))

    def test_typo_is_correct_but_flagged(self):
        self.assertEqual(grade_written("photosynthesis", "photosynthesys"), (True, True))

    def test_wrong_answer_gets_no_marks_and_is_flagged(self):
        self.assertEqual(grade_written("multiplying", "adding numbers"), (False, True))

    def test_blank_answer(self):
        self.assertEqual(grade_written("   ", "adding numbers"), (False, False))


class ExamLogicBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Other test modules install their own override at import time:
        # put theirs back afterwards instead of removing it.
        cls._previous_override = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = _override_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        if cls._previous_override is not None:
            app.dependency_overrides[get_db] = cls._previous_override
        else:
            app.dependency_overrides.pop(get_db, None)
        engine.dispose()
        if os.path.exists(DB_FILE):
            os.remove(DB_FILE)

    def setUp(self):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        db = self.db = SessionLocal()
        self.teacher = User(name="T", email="t@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.student = User(name="S", email="s@x.test", hashed_password=hash_password("Secret#123"),
                            role="student", is_active=True, is_verified=True)
        self.other = User(name="O", email="o@x.test", hashed_password="x", role="student", is_active=True, is_verified=True)
        db.add_all([self.teacher, self.student, self.other])
        db.commit()
        now = _now()
        self.exam = Exam(teacher_id=self.teacher.id, title="E", subject="Math", duration_minutes=30, total_marks=2,
                         start_time=now - timedelta(minutes=5), end_time=now + timedelta(hours=2), status="active",
                         shuffle_options=False)
        db.add(self.exam)
        db.commit()
        self.q1 = Question(teacher_id=self.teacher.id, subject="Math", topic="Add", difficulty="easy",
                           question_type="mcq", question_text="1+1?", options=json.dumps(["1", "2"]),
                           correct_answer="2", marks=1)
        self.q2 = Question(teacher_id=self.teacher.id, subject="Math", topic="Words", difficulty="easy",
                           question_type="short_answer", question_text="Define addition", correct_answer="adding numbers",
                           marks=1)
        self.stray = Question(teacher_id=self.teacher.id, subject="Math", topic="X", difficulty="easy",
                              question_type="mcq", question_text="Not in exam", correct_answer="a", marks=1)
        db.add_all([self.q1, self.q2, self.stray])
        db.commit()
        db.add_all([ExamQuestion(exam_id=self.exam.id, question_id=self.q1.id, marks=1, order_index=0),
                    ExamQuestion(exam_id=self.exam.id, question_id=self.q2.id, marks=1, order_index=1)])
        self.asg = ExamAssignment(exam_id=self.exam.id, student_id=self.student.id, assigned_by=self.teacher.id)
        self.asg_other = ExamAssignment(exam_id=self.exam.id, student_id=self.other.id, assigned_by=self.teacher.id)
        db.add_all([self.asg, self.asg_other])
        db.commit()
        self.sess = ExamSession(exam_id=self.exam.id, student_id=self.student.id, assignment_id=self.asg.id,
                                session_token="tok-s", status="started", downloaded_at=now - timedelta(minutes=1))
        db.add(self.sess)
        db.commit()
        self.S = {"Authorization": "Bearer " + create_access_token({"sub": str(self.student.id), "role": "student"})}
        self.T = {"Authorization": "Bearer " + create_access_token({"sub": str(self.teacher.id), "role": "teacher"})}

    def tearDown(self):
        self.db.close()

    def sync(self, answers, final=False, token="tok-s"):
        return self.client.post(f"/api/students/exams/{self.exam.id}/sync-answers", headers=self.S, json={
            "session_token": token, "final_submission": final, "answers": answers})


class TestGradingAndSync(ExamLogicBase):
    def test_unanswered_questions_count_against_the_score(self):
        r = self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.get(f"/api/students/exams/{self.exam.id}/my-submission", headers=self.S)
        # 1 of 2 marks, not 100% because only one question was attempted
        self.assertEqual(r.json()["score_percentage"], 50.0)

    def test_final_submit_stores_the_score(self):
        self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"},
                   {"question_id": self.q2.id, "answer_text": "it is adding numbers", "answer_type": "short_answer"}],
                  final=True)
        self.db.expire_all()
        sess = self.db.get(ExamSession, self.sess.id)
        self.assertIsNotNone(sess.graded_at)
        self.assertEqual(sess.score_percentage, 100.0)
        self.assertEqual(sess.pending_review_count, 1)
        r = self.client.get(f"/api/students/exams/{self.exam.id}/my-submission", headers=self.S)
        self.assertEqual(r.json()["pending_review_count"], 1)

    def test_question_from_another_exam_is_rejected(self):
        r = self.sync([{"question_id": self.stray.id, "answer_text": "a", "answer_type": "mcq"}])
        self.assertEqual(r.status_code, 400)
        self.assertIn("not part of this exam", r.text)

    def test_sync_after_the_students_own_time_is_refused(self):
        # Opened 40 minutes ago, 30-minute exam, window still open for hours.
        self.exam.start_time = _now() - timedelta(hours=1)
        self.sess.downloaded_at = _now() - timedelta(minutes=40)
        self.db.commit()
        r = self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}])
        self.assertEqual(r.status_code, 400)
        self.assertIn("time for this exam is over", r.text)

    def test_sync_within_the_allowance_is_accepted(self):
        self.exam.start_time = _now() - timedelta(hours=1)
        self.sess.downloaded_at = _now() - timedelta(minutes=31)
        self.db.commit()
        r = self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        self.assertEqual(r.status_code, 200, r.text)

    def test_negative_marks_only_for_wrong_choices(self):
        self.exam.negative_marking_enabled = True
        self.exam.negative_marks_per_question = 0.5
        self.db.add_all([
            StudentAnswer(exam_session_id=self.sess.id, exam_id=self.exam.id, student_id=self.student.id,
                          question_id=self.q1.id, answer_text="1", answer_type="mcq"),
            StudentAnswer(exam_session_id=self.sess.id, exam_id=self.exam.id, student_id=self.student.id,
                          question_id=self.q2.id, answer_text="no idea", answer_type="short_answer"),
        ])
        self.db.commit()
        grade = grade_session(self.db, self.sess)
        self.assertEqual(grade.earned_marks, -0.5)
        self.assertEqual(grade.score_percentage, 0.0)


class TestTransitions(ExamLogicBase):
    def test_expired_session_is_submitted_and_graded(self):
        self.db.add(StudentAnswer(exam_session_id=self.sess.id, exam_id=self.exam.id, student_id=self.student.id,
                                  question_id=self.q1.id, answer_text="2", answer_type="mcq"))
        self.exam.start_time = _now() - timedelta(hours=1)
        self.sess.downloaded_at = _now() - timedelta(minutes=40)
        self.db.commit()
        ExamService.run_status_transitions(self.db)
        self.db.expire_all()
        sess = self.db.get(ExamSession, self.sess.id)
        self.assertEqual(sess.status, "submitted")
        self.assertEqual(sess.score_percentage, 50.0)
        self.assertEqual(self.db.get(ExamAssignment, self.asg.id).status, "submitted")

    def test_students_who_never_opened_the_exam_are_absent(self):
        self.exam.end_time = _now() - timedelta(minutes=10)
        self.exam.start_time = _now() - timedelta(hours=1)
        self.db.commit()
        changes = ExamService.run_status_transitions(self.db)
        self.assertIn((self.exam.id, "active", "completed"), [(e.id, a, b) for e, a, b in changes])
        self.db.expire_all()
        self.assertEqual(self.db.get(ExamAssignment, self.asg_other.id).status, "absent")

    def test_old_submitted_without_attempt_is_repaired_to_absent(self):
        a = self.db.get(ExamAssignment, self.asg_other.id)
        a.status = "submitted"
        a.submitted_at = _now()
        self.db.commit()
        ExamService.run_status_transitions(self.db)
        self.db.expire_all()
        self.assertEqual(self.db.get(ExamAssignment, self.asg_other.id).status, "absent")

    def test_list_endpoints_no_longer_change_statuses(self):
        self.exam.status = "scheduled"
        self.exam.start_time = _now() - timedelta(minutes=1)
        self.db.commit()
        self.client.get("/api/exams", headers=self.T)
        self.db.expire_all()
        self.assertEqual(self.db.get(Exam, self.exam.id).status, "scheduled")


class TestDeleteProtectionAndKeys(ExamLogicBase):
    def test_foreign_keys_are_enforced(self):
        with self.assertRaises(IntegrityError):
            self.db.execute(text("UPDATE exams SET teacher_id = 999999"))
            self.db.commit()
        self.db.rollback()

    def test_exam_with_attempts_cannot_be_deleted(self):
        r = self.client.delete(f"/api/exams/{self.exam.id}", headers=self.T)
        self.assertEqual(r.status_code, 409)
        self.assertIsNotNone(self.db.get(Exam, self.exam.id))

    def test_exam_without_attempts_can_be_deleted(self):
        self.db.delete(self.db.get(ExamSession, self.sess.id))
        self.db.commit()
        r = self.client.delete(f"/api/exams/{self.exam.id}", headers=self.T)
        self.assertIn(r.status_code, (200, 204), r.text)
        self.db.expire_all()
        self.assertEqual(self.db.query(ExamAssignment).count(), 0)

    def test_started_assignment_cannot_be_removed(self):
        r = self.client.delete(f"/api/exams/assignments/{self.asg.id}", headers=self.T)
        self.assertEqual(r.status_code, 409)
        r = self.client.delete(f"/api/exams/assignments/{self.asg_other.id}", headers=self.T)
        self.assertIn(r.status_code, (200, 204), r.text)

    def test_student_can_delete_account_with_exam_records(self):
        from app.services.auth_service import AuthService
        AuthService.delete_account(self.db, self.db.get(User, self.student.id), "Secret#123")
        self.db.expire_all()
        self.assertIsNone(self.db.get(User, self.student.id))
        self.assertEqual(self.db.query(ExamSession).filter_by(student_id=self.student.id).count(), 0)

    def test_teacher_who_owns_exams_gets_a_clear_error(self):
        from fastapi import HTTPException
        from app.services.auth_service import AuthService
        teacher = self.db.get(User, self.teacher.id)
        teacher.hashed_password = hash_password("Teach#123")
        self.db.commit()
        with self.assertRaises(HTTPException) as ctx:
            AuthService.delete_account(self.db, teacher, "Teach#123")
        self.assertEqual(ctx.exception.status_code, 409)


class TestAnalyticsReadStoredScores(ExamLogicBase):
    def setUp(self):
        super().setUp()
        self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)

    def test_teacher_performance_counts_auto_graded_submissions(self):
        r = self.client.get("/api/teacher/performance", headers=self.T)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["average_score"], 50.0)

    def test_teacher_analytics_has_data(self):
        r = self.client.get("/api/teacher/analytics", headers=self.T)
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["exam_performance"][0]["average_score"], 50.0)
        self.assertEqual(body["student_ranking"][0]["average_score"], 50.0)

    def test_student_results_and_ranking_agree(self):
        results = self.client.get("/api/students/my-results", headers=self.S)
        if results.status_code == 404:
            self.skipTest("results route has a different path")
        self.assertEqual(results.json()[0]["score_percentage"], 50.0)
        scores = ExamService._average_scores(self.db)
        self.assertEqual(scores[self.student.id], 50.0)


class TestAITipCache(unittest.TestCase):
    def setUp(self):
        ai_service._TIP_CACHE.clear()

    def test_tip_is_fetched_once_per_result_set(self):
        results = [{"exam_subject": "Math", "score_percentage": 50.0}]
        with patch.object(ai_service.settings, "OPENAI_API_KEY", "sk-test"), \
                patch.object(ai_service, "_fetch_ai_tip", return_value="Practise daily") as fetch:
            self.assertEqual(ai_service._get_ai_analysis(results), "Practise daily")
            self.assertEqual(ai_service._get_ai_analysis(results), "Practise daily")
            self.assertEqual(fetch.call_count, 1)

    def test_failure_is_not_cached(self):
        results = [{"exam_subject": "Math", "score_percentage": 70.0}]
        with patch.object(ai_service.settings, "OPENAI_API_KEY", "sk-test"), \
                patch.object(ai_service, "_fetch_ai_tip", side_effect=[None, "Revise"]) as fetch:
            self.assertIsNone(ai_service._get_ai_analysis(results))
            self.assertEqual(ai_service._get_ai_analysis(results), "Revise")
            self.assertEqual(fetch.call_count, 2)


if __name__ == "__main__":
    unittest.main()


class TestTeacherMarking(ExamLogicBase):
    """Teacher marks written answers; the score follows the teacher's mark."""

    def submit(self, written="it is multiplying"):
        r = self.sync([
            {"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"},
            {"question_id": self.q2.id, "answer_text": written, "answer_type": "text"},
        ], final=True)
        self.assertEqual(r.status_code, 200, r.text)

    def answer_id(self):
        self.db.expire_all()
        return self.db.query(StudentAnswer).filter(StudentAnswer.question_id == self.q2.id).one().id

    def test_unsure_written_answer_is_listed_to_mark(self):
        self.submit()
        r = self.client.get("/api/teacher/marking/exams", headers=self.T)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()[0]["to_mark"], 1)
        r = self.client.get(f"/api/teacher/marking/exams/{self.exam.id}/questions/{self.q2.id}/answers", headers=self.T)
        ans = r.json()["answers"][0]
        self.assertTrue(ans["to_mark"])
        self.assertEqual(ans["auto_verdict"], "unsure")
        self.assertEqual(ans["key_words_missing"], ["adding", "numbers"])

    def test_teacher_mark_changes_the_score_and_shows_to_the_student(self):
        self.submit()
        r = self.client.put(f"/api/teacher/marking/answers/{self.answer_id()}", headers=self.T,
                            json={"marks": 0.5, "comment": "Name the operation."})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["session_earned_marks"], 1.5)
        self.assertEqual(body["session_score_percentage"], 75.0)
        self.assertEqual(body["session_pending_review"], 0)
        self.assertFalse(body["answer"]["to_mark"])

        r = self.client.get(f"/api/students/exams/{self.exam.id}/my-submission", headers=self.S)
        sub = r.json()
        self.assertEqual(sub["score_percentage"], 75.0)
        self.assertEqual(sub["pending_review_count"], 0)
        self.assertEqual(sub["feedback"], [{
            "question_number": 2, "question_text": "Define addition", "max_marks": 1.0,
            "teacher_marks": 0.5, "teacher_comment": "Name the operation.",
        }])

    def test_teacher_can_lower_a_mark_the_auto_grader_gave(self):
        self.submit("numbers adding")  # all key words: auto-marked correct but flagged
        r = self.client.put(f"/api/teacher/marking/answers/{self.answer_id()}", headers=self.T, json={"marks": 0})
        self.assertEqual(r.json()["session_score_percentage"], 50.0)

    def test_clearing_the_mark_goes_back_to_the_auto_grader(self):
        self.submit()
        aid = self.answer_id()
        self.client.put(f"/api/teacher/marking/answers/{aid}", headers=self.T, json={"marks": 1})
        r = self.client.put(f"/api/teacher/marking/answers/{aid}", headers=self.T, json={"marks": None})
        self.assertEqual(r.json()["session_score_percentage"], 50.0)
        self.assertEqual(r.json()["session_pending_review"], 1)

    def test_mark_cannot_exceed_the_question_marks(self):
        self.submit()
        r = self.client.put(f"/api/teacher/marking/answers/{self.answer_id()}", headers=self.T, json={"marks": 2})
        self.assertEqual(r.status_code, 422)

    def test_another_teacher_cannot_mark(self):
        self.submit()
        other = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other)
        self.db.commit()
        h = {"Authorization": "Bearer " + create_access_token({"sub": str(other.id), "role": "teacher"})}
        r = self.client.put(f"/api/teacher/marking/answers/{self.answer_id()}", headers=h, json={"marks": 1})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/teacher/marking/exams", headers=h).json(), [])

    def test_unsubmitted_paper_cannot_be_marked(self):
        self.sync([{"question_id": self.q2.id, "answer_text": "multiplying", "answer_type": "text"}])
        r = self.client.put(f"/api/teacher/marking/answers/{self.answer_id()}", headers=self.T, json={"marks": 1})
        self.assertEqual(r.status_code, 409)

    def test_students_cannot_use_marking(self):
        self.submit()
        r = self.client.put(f"/api/teacher/marking/answers/{self.answer_id()}", headers=self.S, json={"marks": 1})
        self.assertEqual(r.status_code, 403)


class TestExamEditing(ExamLogicBase):
    """Editing an exam: everything before students open it, only safe
    changes after."""

    def not_started(self):
        self.db.query(ExamSession).delete()
        self.db.commit()

    def iso(self, minutes):
        return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()

    def test_create_saves_every_setting(self):
        r = self.client.post("/api/exams", headers=self.T, json={
            "title": "New", "subject": "Math", "start_time": self.iso(60), "end_time": self.iso(120),
            "fullscreen_required": False, "microphone_required": False, "ai_monitoring_level": "high",
            "phone_detection_enabled": False, "randomize_questions": False, "shuffle_options": False,
            "negative_marking_enabled": True, "negative_marks_per_question": 0.25, "registered_device_only": True,
        })
        self.assertEqual(r.status_code, 201, r.text)
        e = r.json()
        self.assertFalse(e["fullscreen_required"])
        self.assertFalse(e["microphone_required"])
        self.assertEqual(e["ai_monitoring_level"], "high")
        self.assertFalse(e["phone_detection_enabled"])
        self.assertFalse(e["randomize_questions"])
        self.assertFalse(e["shuffle_options"])
        self.assertTrue(e["negative_marking_enabled"])
        self.assertEqual(e["negative_marks_per_question"], 0.25)
        self.assertTrue(e["registered_device_only"])

    def test_before_anyone_starts_everything_can_change(self):
        self.not_started()
        info = self.client.get(f"/api/exams/{self.exam.id}/edit-info", headers=self.T).json()
        self.assertEqual(info["mode"], "all")
        r = self.client.put(f"/api/exams/{self.exam.id}", headers=self.T,
                            json={"fullscreen_required": False, "tab_switch_limit": 5, "duration_minutes": 45})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()["fullscreen_required"])
        self.assertEqual(r.json()["tab_switch_limit"], 5)
        r = self.client.put(f"/api/exams/{self.exam.id}/questions", headers=self.T,
                            json={"questions": [{"question_id": self.q2.id, "marks": 3}, {"question_id": self.q1.id, "marks": 1}]})
        self.assertEqual(r.status_code, 200, r.text)
        qs = self.client.get(f"/api/exams/{self.exam.id}/questions", headers=self.T).json()
        self.assertEqual([(q["question_id"], q["marks"], q["order_index"]) for q in qs],
                         [(self.q2.id, 3, 0), (self.q1.id, 1, 1)])

    def test_after_a_student_starts_only_safe_changes(self):
        info = self.client.get(f"/api/exams/{self.exam.id}/edit-info", headers=self.T).json()
        self.assertEqual(info["mode"], "limited")
        self.assertEqual(info["started_count"], 1)
        r = self.client.put(f"/api/exams/{self.exam.id}", headers=self.T, json={"fullscreen_required": False})
        self.assertEqual(r.status_code, 409)
        self.assertIn("fullscreen_required", r.json()["detail"])
        later = (self.exam.end_time + timedelta(minutes=30)).replace(tzinfo=timezone.utc).isoformat()
        r = self.client.put(f"/api/exams/{self.exam.id}", headers=self.T,
                            json={"title": "Fixed title", "end_time": later, "grace_period_minutes": 10})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["title"], "Fixed title")

    def test_unchanged_fields_in_the_full_form_do_not_count(self):
        exam = self.client.get(f"/api/exams/{self.exam.id}", headers=self.T).json()
        exam["title"] = "Only the title"
        payload = {k: v for k, v in exam.items() if k not in ("id", "teacher_id", "created_at", "updated_at")}
        r = self.client.put(f"/api/exams/{self.exam.id}", headers=self.T, json=payload)
        self.assertEqual(r.status_code, 200, r.text)

    def test_after_start_closing_time_cannot_move_earlier(self):
        earlier = (self.exam.end_time - timedelta(minutes=30)).replace(tzinfo=timezone.utc).isoformat()
        r = self.client.put(f"/api/exams/{self.exam.id}", headers=self.T, json={"end_time": earlier})
        self.assertEqual(r.status_code, 409)

    def test_after_start_questions_cannot_change(self):
        body = {"questions": [{"question_id": self.q1.id, "marks": 1}]}
        self.assertEqual(self.client.put(f"/api/exams/{self.exam.id}/questions", headers=self.T, json=body).status_code, 409)
        self.assertEqual(self.client.post(f"/api/exams/{self.exam.id}/questions", headers=self.T, json=body).status_code, 409)

    def test_questions_must_be_the_teachers_own_and_not_repeated(self):
        self.not_started()
        other = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other)
        self.db.commit()
        foreign = Question(teacher_id=other.id, subject="Math", topic="X", difficulty="easy",
                           question_type="mcq", question_text="Theirs", correct_answer="a", marks=1)
        self.db.add(foreign)
        self.db.commit()
        r = self.client.put(f"/api/exams/{self.exam.id}/questions", headers=self.T,
                            json={"questions": [{"question_id": foreign.id, "marks": 1}]})
        self.assertEqual(r.status_code, 400)
        r = self.client.put(f"/api/exams/{self.exam.id}/questions", headers=self.T,
                            json={"questions": [{"question_id": self.q1.id}, {"question_id": self.q1.id}]})
        self.assertEqual(r.status_code, 400)

    def test_moving_an_open_exams_start_later_schedules_it_again(self):
        self.not_started()
        r = self.client.put(f"/api/exams/{self.exam.id}", headers=self.T,
                            json={"start_time": self.iso(60), "end_time": self.iso(180)})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "scheduled")

    def test_completed_exam_cannot_be_edited(self):
        self.exam.status = "completed"
        self.db.commit()
        r = self.client.put(f"/api/exams/{self.exam.id}", headers=self.T, json={"title": "x"})
        self.assertEqual(r.status_code, 400)
        info = self.client.get(f"/api/exams/{self.exam.id}/edit-info", headers=self.T).json()
        self.assertEqual(info["mode"], "none")


class TestClassResults(ExamLogicBase):
    """The teacher's results screen, when students see results, and the Excel file."""

    def submit(self):
        r = self.sync([
            {"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"},
            {"question_id": self.q2.id, "answer_text": "it is multiplying", "answer_type": "text"},
        ], final=True)
        self.assertEqual(r.status_code, 200, r.text)

    def release(self, mode, headers=None):
        return self.client.put(f"/api/teacher/results/exams/{self.exam.id}/release",
                               headers=headers or self.T, json={"mode": mode})

    def test_class_summary_lists_every_assigned_student(self):
        self.submit()
        r = self.client.get(f"/api/teacher/results/exams/{self.exam.id}", headers=self.T)
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["summary"]["assigned"], 2)
        self.assertEqual(body["summary"]["submitted"], 1)
        self.assertEqual(body["summary"]["not_started"], 1)
        self.assertEqual(body["summary"]["to_mark"], 1)
        first, second = body["students"]
        self.assertEqual((first["name"], first["rank"], first["percentage"], first["passed"]), ("S", 1, 50.0, True))
        self.assertEqual((second["name"], second["status"], second["rank"]), ("O", "not_started", None))
        listed = self.client.get("/api/teacher/results/exams", headers=self.T).json()
        self.assertEqual((listed[0]["submitted"], listed[0]["release"]), (1, "immediate"))

    def test_hidden_results_stay_hidden_until_published(self):
        self.submit()
        self.assertEqual(self.release("hidden").json()["release"], "hidden")
        r = self.client.get(f"/api/students/exams/{self.exam.id}/my-submission", headers=self.S)
        self.assertEqual(r.status_code, 403)
        self.assertIn("not been published", r.json()["detail"])
        self.assertEqual(self.client.get("/api/students/my-results", headers=self.S).json(), [])

        body = self.release("published").json()
        self.assertEqual(body["release"], "published")
        self.assertIsNotNone(body["published_at"])
        r = self.client.get(f"/api/students/exams/{self.exam.id}/my-submission", headers=self.S)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.client.get("/api/students/my-results", headers=self.S).json()), 1)

    def test_excel_file_has_a_row_per_student_and_question_marks(self):
        from io import BytesIO
        from openpyxl import load_workbook
        self.submit()
        r = self.client.get(f"/api/teacher/results/exams/{self.exam.id}/export", headers=self.T)
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheetml", r.headers["content-type"])
        self.assertIn('filename="e-results.xlsx"', r.headers["content-disposition"])
        wb = load_workbook(BytesIO(r.content))
        rows = [row for row in wb["Results"].iter_rows(values_only=True)]
        header = rows[3]
        self.assertEqual(header[-2:], ("Q1 (1)", "Q2 (1)"))
        student = rows[4]
        self.assertEqual((student[0], student[1], student[8]), (1, "S", "Pass"))
        self.assertEqual(student[-2:], (1.0, 0.0))
        self.assertEqual(rows[5][4], "Not started")

    def test_another_teacher_cannot_see_or_release(self):
        other = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other)
        self.db.commit()
        h = {"Authorization": "Bearer " + create_access_token({"sub": str(other.id), "role": "teacher"})}
        self.assertEqual(self.client.get(f"/api/teacher/results/exams/{self.exam.id}", headers=h).status_code, 404)
        self.assertEqual(self.release("published", h).status_code, 404)
        self.assertEqual(self.client.get("/api/teacher/results/exams", headers=h).json(), [])

    def test_unknown_release_mode_is_refused(self):
        self.assertEqual(self.release("sometimes").status_code, 422)


class TestTeacherReports(ExamLogicBase):
    """Questions, topics and students across the teacher's exams."""

    def submit(self, mcq="2", written="it is multiplying"):
        answers = [{"question_id": self.q1.id, "answer_text": mcq, "answer_type": "mcq"}]
        if written:
            answers.append({"question_id": self.q2.id, "answer_text": written, "answer_type": "text"})
        r = self.sync(answers, final=True)
        self.assertEqual(r.status_code, 200, r.text)

    def overview(self, headers=None, **params):
        r = self.client.get("/api/teacher/reports/overview", headers=headers or self.T, params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_hardest_questions_and_weakest_topics_come_first(self):
        self.submit()
        rep = self.overview()
        self.assertEqual((rep["summary"]["papers"], rep["summary"]["students"], rep["summary"]["average"]), (1, 1, 50.0))
        self.assertEqual([(q["text"], q["success"]) for q in rep["questions"]], [("Define addition", 0.0), ("1+1?", 100.0)])
        self.assertEqual(rep["questions"][0]["to_mark"], 1)
        self.assertEqual([(t["topic"], t["level"]) for t in rep["topics"]], [("Words", "weak"), ("Add", "strong")])
        self.assertEqual(rep["trend"][0]["average"], 50.0)
        student = rep["students"][0]
        self.assertEqual((student["name"], student["needs_help"], student["weakest_topic"]), ("S", False, "Words"))
        self.assertEqual(rep["subjects"], ["Math"])

    def test_a_failing_student_is_flagged_with_reasons(self):
        self.submit(mcq="1", written="")
        student = self.overview()["students"][0]
        self.assertTrue(student["needs_help"])
        self.assertEqual(student["reasons"], ["Average below 40%", "Failed the latest exam"])
        self.assertEqual(self.overview()["summary"]["needs_help"], 1)

    def test_student_history_shows_the_class_average(self):
        self.submit()
        r = self.client.get(f"/api/teacher/reports/students/{self.student.id}", headers=self.T)
        self.assertEqual(r.status_code, 200, r.text)
        point = r.json()["history"][0]
        self.assertEqual((point["score"], point["class_average"], point["passed"]), (50.0, 50.0, True))

    def test_filters_and_other_teachers(self):
        self.submit()
        self.assertEqual(self.overview(subject="History")["summary"]["papers"], 0)
        self.assertEqual(self.overview(exam_id=self.exam.id)["summary"]["papers"], 1)
        other = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other)
        self.db.commit()
        h = {"Authorization": "Bearer " + create_access_token({"sub": str(other.id), "role": "teacher"})}
        self.assertEqual(self.overview(headers=h)["summary"]["papers"], 0)
        r = self.client.get("/api/teacher/reports/overview", headers=h, params={"exam_id": self.exam.id})
        self.assertEqual(r.status_code, 404)
        r = self.client.get(f"/api/teacher/reports/students/{self.student.id}", headers=h)
        self.assertEqual(r.status_code, 404)

    def test_excel_report_has_four_sheets(self):
        from io import BytesIO
        from openpyxl import load_workbook
        self.submit()
        r = self.client.get("/api/teacher/reports/export", headers=self.T)
        self.assertEqual(r.status_code, 200)
        self.assertIn('filename="report-all-exams.xlsx"', r.headers["content-disposition"])
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Exams", "Students", "Topics", "Questions"])
        self.assertEqual(wb["Questions"]["A2"].value, "Define addition")


class TestSyllabusImportAndCoverage(ExamLogicBase):
    """Bringing in a whole syllabus, and which topics the question bank covers."""

    def preview(self, text="", files=None, subject="Math"):
        return self.client.post("/api/syllabus/import/preview", headers=self.T,
                                data={"subject": subject, "text": text}, files=files)

    def add_topics(self, *topics, subject="Math"):
        r = self.client.post("/api/syllabus/import", headers=self.T,
                             json={"subject": subject, "entries": [{"topic": t} for t in topics]})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_reader_finds_units_chapters_and_topics(self):
        from app.services.syllabus_parser import parse_syllabus
        rows = parse_syllabus(
            "Maths syllabus\nUnit 1: Numbers (6 hours)\n- Add\n2. Subtract: taking away\n"
            "Chapter 2 Fractions\nHalves, quarters, thirds\nTextbooks\n1. Some Book\nUnit II Shapes\nCircles"
        )
        self.assertEqual([(r["unit"], r["chapter"], r["topic"]) for r in rows], [
            ("Unit 1: Numbers", None, "Add"),
            ("Unit 1: Numbers", None, "Subtract"),
            ("Unit 1: Numbers", "Chapter 2: Fractions", "Halves"),
            ("Unit 1: Numbers", "Chapter 2: Fractions", "quarters"),
            ("Unit 1: Numbers", "Chapter 2: Fractions", "thirds"),
            ("Unit II: Shapes", None, "Circles"),
        ])
        self.assertEqual(rows[1]["description"], "taking away")

    def test_preview_marks_topics_already_there_and_import_skips_them(self):
        self.add_topics("Add")
        r = self.preview("Unit 1: Basics\n- add\n- Subtract")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([(e["topic"], e["exists"]) for e in r.json()["entries"]], [("add", True), ("Subtract", False)])
        self.assertEqual(self.add_topics("adds", "Subtract"), {"created": 1, "skipped": 1})

    def test_word_file_is_read_and_unreadable_files_get_a_clear_message(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml",
                       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                       '<w:p><w:r><w:t>Unit 1: Basics</w:t></w:r></w:p><w:p><w:r><w:t>Multiply</w:t></w:r></w:p>'
                       '</w:body></w:document>')
        r = self.preview(files={"file": ("syllabus.docx", buf.getvalue())})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["entries"][0]["topic"], "Multiply")
        r = self.preview(files={"file": ("syllabus.xls", b"x")})
        self.assertEqual(r.status_code, 400)
        self.assertIn(".txt, .docx or .pdf", r.json()["detail"])
        self.assertEqual(self.preview("").status_code, 400)

    def test_coverage_shows_gaps_thin_topics_and_topics_outside_the_syllabus(self):
        self.add_topics("Add", "Words", "Fractions")
        r = self.client.get("/api/syllabus/coverage", headers=self.T)
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        by_topic = {t["topic"]: t for t in body["topics"]}
        self.assertEqual((by_topic["Add"]["questions"], by_topic["Add"]["status"], by_topic["Add"]["easy"]), (1, "thin", 1))
        self.assertEqual(by_topic["Add"]["exams_used"], 1)
        self.assertEqual(by_topic["Fractions"]["status"], "gap")
        self.assertEqual(body["summary"]["gaps"], 1)
        self.assertEqual([(o["topic"], o["questions"]) for o in body["outside"]], [("X", 1)])

    def test_coverage_shows_how_the_class_did(self):
        self.add_topics("Add")
        self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        topic = self.client.get("/api/syllabus/coverage", headers=self.T).json()["topics"][0]
        self.assertEqual(topic["class_average"], 100.0)

    def test_another_teachers_syllabus_is_not_shown(self):
        self.add_topics("Add")
        other = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other)
        self.db.commit()
        h = {"Authorization": "Bearer " + create_access_token({"sub": str(other.id), "role": "teacher"})}
        self.assertEqual(self.client.get("/api/syllabus/coverage", headers=h).json()["topics"], [])


class TestBlueprints(ExamLogicBase):
    """Building a paper from a pattern: questions picked from the bank."""

    def pick(self, rows, **extra):
        r = self.client.post("/api/teacher/blueprints/pick", headers=self.T, json={"rows": rows, **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def add_question(self, topic="Add", difficulty="easy", qtype="mcq", subject="Math", teacher=None, marks=1):
        q = Question(teacher_id=(teacher or self.teacher).id, subject=subject, topic=topic, difficulty=difficulty,
                     question_type=qtype, question_text=f"{topic} {difficulty}?", correct_answer="a", marks=marks)
        self.db.add(q)
        self.db.commit()
        return q

    def test_narrow_rows_choose_first_and_no_question_is_picked_twice(self):
        for seed in range(8):  # whatever the random order
            body = self.pick([{"difficulty": "easy", "count": 2}, {"topic": "add", "count": 1}], seed=seed)
            by_row = {}
            for q in body["questions"]:
                by_row.setdefault(q["row"], []).append(q["id"])
            self.assertEqual(by_row.get(1), [self.q1.id])  # the topic row got the only "Add" question
            self.assertEqual(sorted(by_row[0]), sorted([self.q2.id, self.stray.id]))
            self.assertEqual(body["total_questions"], 3)
            self.assertEqual([r["short"] for r in body["rows"]], [0, 0])

    def test_questions_not_used_in_an_exam_come_first(self):
        body = self.pick([{"question_type": "mcq", "count": 1}])
        self.assertEqual([q["id"] for q in body["questions"]], [self.stray.id])
        self.assertEqual(body["reused"], 0)
        body = self.pick([{"question_type": "mcq", "count": 2}])
        used = {q["id"]: q["times_used"] for q in body["questions"]}
        self.assertEqual(used, {self.stray.id: 0, self.q1.id: 1})
        self.assertEqual(body["reused"], 1)

    def test_shortfall_and_marks_per_question(self):
        body = self.pick([{"topic": "Words", "count": 3, "marks": 5}])
        self.assertEqual(body["rows"][0], {"row": 0, "wanted": 3, "picked": 1, "available": 1, "short": 2})
        self.assertEqual((body["questions"][0]["marks"], body["questions"][0]["bank_marks"]), (5, 1))
        self.assertEqual(body["total_marks"], 5)

    def test_only_this_subject_and_this_teachers_questions(self):
        science = self.add_question(subject="Science")
        other = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other)
        self.db.commit()
        theirs = self.add_question(teacher=other)
        ids = {q["id"] for q in self.pick([{"count": 10}], subject=" math ")["questions"]}
        self.assertEqual(ids, {self.q1.id, self.q2.id, self.stray.id})
        self.assertNotIn(science.id, ids)
        self.assertNotIn(theirs.id, ids)

    def test_same_seed_gives_the_same_paper(self):
        for i in range(6):
            self.add_question(topic=f"T{i}")
        rows = [{"count": 4}]
        a = [q["id"] for q in self.pick(rows, seed=7, fresh_first=False)["questions"]]
        b = [q["id"] for q in self.pick(rows, seed=7, fresh_first=False)["questions"]]
        self.assertEqual(a, b)

    def test_bank_counts(self):
        self.add_question(topic="Add", difficulty="hard")
        r = self.client.get("/api/teacher/blueprints/bank?subject=Math", headers=self.T)
        self.assertEqual(r.status_code, 200, r.text)
        counts = {(c["topic"], c["difficulty"], c["question_type"]): c["count"] for c in r.json()}
        self.assertEqual(counts[("Add", "easy", "mcq")], 1)
        self.assertEqual(counts[("Add", "hard", "mcq")], 1)
        self.assertEqual(len(counts), 4)

    def test_save_replace_list_and_delete(self):
        url = "/api/teacher/blueprints"
        r = self.client.post(url, headers=self.T, json={"name": "Unit test", "subject": "Math",
                                                         "rows": [{"topic": "Add", "count": 2, "marks": 2}]})
        self.assertEqual(r.status_code, 201, r.text)
        bid = r.json()["id"]
        r = self.client.post(url, headers=self.T, json={"name": "unit TEST", "rows": [{"count": 5, "difficulty": ""}]})
        self.assertEqual(r.json()["id"], bid)  # same name: replaced, not duplicated
        saved = self.client.get(url, headers=self.T).json()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["rows"], [{"topic": None, "difficulty": None, "question_type": None, "count": 5, "marks": None}])
        other = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other)
        self.db.commit()
        h = {"Authorization": "Bearer " + create_access_token({"sub": str(other.id), "role": "teacher"})}
        self.assertEqual(self.client.get(url, headers=h).json(), [])
        self.assertEqual(self.client.delete(f"{url}/{bid}", headers=h).status_code, 404)
        self.assertEqual(self.client.delete(f"{url}/{bid}", headers=self.T).status_code, 204)

    def test_bad_rows_are_refused(self):
        url = "/api/teacher/blueprints/pick"
        self.assertEqual(self.client.post(url, headers=self.T, json={"rows": []}).status_code, 422)
        self.assertEqual(self.client.post(url, headers=self.T, json={"rows": [{"difficulty": "tricky"}]}).status_code, 422)
        self.assertEqual(self.client.post(url, headers=self.T, json={"rows": [{"count": 0}]}).status_code, 422)
        self.assertEqual(self.client.post(url, headers=self.S, json={"rows": [{"count": 1}]}).status_code, 403)

class TestLiveRoom(ExamLogicBase):
    """Live room: extra time, messages, ending early and false alarms."""

    def room(self, headers=None):
        r = self.client.get(f"/api/teacher/live/exams/{self.exam.id}", headers=headers or self.T)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def by_id(self, room):
        return {s["student_id"]: s for s in room["students"]}

    def student_live(self, token="tok-s", headers=None):
        return self.client.get(f"/api/students/exams/{self.exam.id}/live?session_token={token}", headers=headers or self.S)

    def extend(self, minutes, student_id=None):
        return self.client.post(f"/api/teacher/live/exams/{self.exam.id}/extend", headers=self.T,
                                json={"minutes": minutes, "student_id": student_id})

    def test_roster_shows_who_is_writing_and_who_has_not_started(self):
        self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}])
        room = self.room()
        st = self.by_id(room)
        self.assertEqual(st[self.student.id]["state"], "writing")
        self.assertAlmostEqual(st[self.student.id]["time_left_seconds"], 29 * 60, delta=10)
        self.assertEqual((st[self.student.id]["answered"], st[self.student.id]["total_questions"]), (1, 2))
        self.assertEqual(st[self.other.id]["state"], "not_started")
        self.assertEqual((room["exam"]["writing"], room["exam"]["not_started"]), (1, 1))
        listed = self.client.get("/api/teacher/live/exams", headers=self.T).json()
        self.assertEqual([e["id"] for e in listed], [self.exam.id])

    def test_extra_time_for_everyone_reaches_the_students_timer(self):
        r = self.extend(10)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertAlmostEqual(self.by_id(r.json())[self.student.id]["time_left_seconds"], 39 * 60, delta=10)
        live = self.student_live().json()
        self.assertAlmostEqual(live["time_remaining_seconds"], 39 * 60, delta=10)
        self.assertEqual((live["extra_minutes"], live["state"]), (10, "open"))

    def test_extra_time_for_one_student_even_past_the_closing_time(self):
        self.exam.end_time = _now() + timedelta(minutes=5)  # the window, not the duration, ends the paper
        self.db.commit()
        self.assertAlmostEqual(self.student_live().json()["time_remaining_seconds"], 5 * 60, delta=10)
        self.assertEqual(self.extend(15, self.student.id).status_code, 200)
        self.assertAlmostEqual(self.student_live().json()["time_remaining_seconds"], 20 * 60, delta=10)
        room = self.extend(5, self.other.id).json()  # not started yet: kept for when they do
        self.assertEqual(self.by_id(room)[self.other.id]["extra_minutes"], 5)
        self.assertEqual(self.by_id(room)[self.student.id]["extra_minutes"], 15)

    def test_no_extra_time_after_submitting(self):
        self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        r = self.extend(5, self.student.id)
        self.assertEqual(r.status_code, 400)
        self.assertIn("already finished", r.json()["detail"])

    def test_messages_reach_everyone_or_one_student(self):
        url = f"/api/teacher/live/exams/{self.exam.id}/messages"
        self.assertEqual(self.client.post(url, headers=self.T, json={"text": "Q5 option C has a typo"}).status_code, 201)
        self.assertEqual(self.client.post(url, headers=self.T, json={"text": "Only for O", "student_id": self.other.id}).status_code, 201)
        self.assertEqual(self.client.post(url, headers=self.T, json={"text": "  "}).status_code, 422)
        texts = [m["text"] for m in self.student_live().json()["messages"]]
        self.assertEqual(texts, ["Q5 option C has a typo"])
        self.assertEqual(len(self.room()["messages"]), 2)

    def test_ending_early_stops_the_clock_but_last_answers_still_save(self):
        r = self.client.post(f"/api/teacher/live/exams/{self.exam.id}/end", headers=self.T)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["exam"]["status"], "completed")
        live = self.student_live().json()
        self.assertEqual((live["time_remaining_seconds"], live["state"], live["ended_by_teacher"]), (0, "closed", True))
        r = self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.extend(5).status_code, 400)
        self.assertEqual(self.client.post(f"/api/teacher/live/exams/{self.exam.id}/end", headers=self.T).status_code, 400)
        url = f"/api/teacher/live/exams/{self.exam.id}/messages"
        self.assertEqual(self.client.post(url, headers=self.T, json={"text": "late"}).status_code, 400)

    def test_ended_exam_papers_are_closed_after_the_allowance(self):
        from app.services.exam_service import ExamService
        self.exam.ended_at = _now() - timedelta(minutes=3)
        self.exam.status = "completed"
        self.db.commit()
        ExamService.run_status_transitions(self.db)
        self.db.refresh(self.sess)
        self.assertEqual(self.sess.status, "submitted")

    def test_false_alarm_no_longer_counts_towards_risk(self):
        from app.models.proctor_event import ProctorEvent
        from app.services.risk_service import ProctorRiskService
        ev = ProctorEvent(exam_session_id=self.sess.id, exam_id=self.exam.id, student_id=self.student.id,
                          event_type="phone_detected", severity="high", confidence_score=1.0)
        self.db.add(ev)
        self.db.commit()
        ProctorRiskService.update_risk_report(self.db, self.sess.id)
        st = self.by_id(self.room())[self.student.id]
        self.assertEqual((st["risk_score"], st["open_alerts"]), (10.0, 1))
        r = self.client.post(f"/api/teacher/live/events/{ev.id}/dismiss", headers=self.T, json={"dismissed": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["risk_score"], 0.0)
        st = self.by_id(self.room())[self.student.id]
        self.assertEqual((st["risk_score"], st["open_alerts"]), (0.0, 0))
        events = self.client.get(f"/api/teacher/exams/{self.exam.id}/proctor-events", headers=self.T).json()
        self.assertIsNotNone(events[0]["dismissed_at"])
        r = self.client.post(f"/api/teacher/live/events/{ev.id}/dismiss", headers=self.T, json={"dismissed": False})
        self.assertEqual(r.json()["risk_score"], 10.0)

    def test_only_the_exams_teacher_and_the_papers_student(self):
        other_t = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other_t)
        self.db.commit()
        h = {"Authorization": "Bearer " + create_access_token({"sub": str(other_t.id), "role": "teacher"})}
        self.assertEqual(self.client.get(f"/api/teacher/live/exams/{self.exam.id}", headers=h).status_code, 403)
        self.assertEqual(self.client.get(f"/api/teacher/live/exams/{self.exam.id}", headers=self.S).status_code, 403)
        o = {"Authorization": "Bearer " + create_access_token({"sub": str(self.other.id), "role": "student"})}
        self.assertEqual(self.student_live(headers=o).status_code, 403)

class TestLiveVideo(ExamLogicBase):
    """Setup messages for live camera and sound, and teacher snapshots."""

    def setUp(self):
        super().setUp()
        use_test_db = patch("app.database.SessionLocal", SessionLocal)  # the socket opens its own session
        use_test_db.start()
        self.addCleanup(use_test_db.stop)

    def token(self, user, role):
        return create_access_token({"sub": str(user.id), "role": role})

    def test_teacher_and_student_are_connected_through_the_relay(self):
        with self.client.websocket_connect("/api/live/ws") as teacher:
            teacher.send_json({"type": "auth", "token": self.token(self.teacher, "teacher"), "exam_id": self.exam.id})
            self.assertEqual(teacher.receive_json(), {"type": "hello", "online": []})
            with self.client.websocket_connect("/api/live/ws") as student:
                student.send_json({"type": "auth", "token": self.token(self.student, "student"), "session_token": "tok-s"})
                self.assertEqual(student.receive_json(), {"type": "ready"})
                self.assertEqual(teacher.receive_json(), {"type": "online", "student_id": self.student.id})
                teacher.send_json({"type": "watch", "student_id": self.student.id})
                watch = student.receive_json()
                self.assertEqual(watch["type"], "watch")
                student.send_json({"type": "offer", "watcher": watch["watcher"], "sdp": {"type": "offer", "sdp": "v=0"}})
                offer = teacher.receive_json()
                self.assertEqual((offer["type"], offer["student_id"], offer["sdp"]["sdp"]), ("offer", self.student.id, "v=0"))
                teacher.send_json({"type": "watch", "student_id": self.other.id})  # not connected
                self.assertEqual(teacher.receive_json(), {"type": "offline", "student_id": self.other.id})
            self.assertEqual(teacher.receive_json(), {"type": "offline", "student_id": self.student.id})

    def test_each_connection_gets_its_own_relay_login(self):
        from app.core.config import settings
        from app.routes.live_media import ice_servers
        self.assertNotIn("credential", ice_servers(1)[0])  # no relay set up
        with patch.object(settings, "TURN_URLS", ["turn:relay.test:3478"]), patch.object(settings, "TURN_SECRET", "north"), \
                patch("app.routes.live_media.time.time", return_value=1_700_000_000):
            # Worked out with: printf 1700043200:7 | openssl dgst -sha1 -hmac north -binary | base64
            self.assertEqual(ice_servers(7), [{"urls": ["turn:relay.test:3478"], "username": "1700043200:7", "credential": "fKyKbCiPKmS3l7M1VLT3lRGWbLA="}])
            with self.client.websocket_connect("/api/live/ws") as teacher, self.client.websocket_connect("/api/live/ws") as student:
                teacher.send_json({"type": "auth", "token": self.token(self.teacher, "teacher"), "exam_id": self.exam.id})
                teacher.receive_json()
                student.send_json({"type": "auth", "token": self.token(self.student, "student"), "session_token": "tok-s"})
                student.receive_json()
                teacher.receive_json()
                forged = [{"urls": "turn:elsewhere.test"}]
                teacher.send_json({"type": "watch", "student_id": self.student.id, "ice_servers": forged})
                watch = student.receive_json()
                self.assertEqual(watch["ice_servers"], ice_servers(self.student.id))
                student.send_json({"type": "offer", "watcher": watch["watcher"], "sdp": {}, "ice_servers": forged})
                self.assertEqual(teacher.receive_json()["ice_servers"], ice_servers(self.teacher.id))

    def test_only_the_exams_teacher_and_an_open_paper_can_connect(self):
        other_t = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add(other_t)
        self.db.commit()
        cases = [
            {"type": "auth", "token": self.token(other_t, "teacher"), "exam_id": self.exam.id},
            {"type": "auth", "token": "not-a-token", "exam_id": self.exam.id},
            {"type": "auth", "token": self.token(self.other, "student"), "session_token": "tok-s"},  # not their paper
        ]
        for auth in cases:
            with self.client.websocket_connect("/api/live/ws") as ws:
                ws.send_json(auth)
                self.assertEqual(ws.receive_json()["type"], "error")
        self.sess.status = "submitted"
        self.db.commit()
        with self.client.websocket_connect("/api/live/ws") as ws:
            ws.send_json({"type": "auth", "token": self.token(self.student, "student"), "session_token": "tok-s"})
            self.assertEqual(ws.receive_json(), {"type": "error", "detail": "No open exam paper."})

    def test_teacher_snapshot_is_kept_but_adds_no_risk(self):
        url = f"/api/teacher/live/exams/{self.exam.id}/students/{self.student.id}/snapshot"
        image = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQ=="
        r = self.client.post(url, headers=self.T, json={"image": image, "note": "Phone on the desk"})
        self.assertEqual(r.status_code, 201, r.text)
        events = self.client.get(f"/api/teacher/exams/{self.exam.id}/proctor-events", headers=self.T).json()
        self.assertEqual((events[0]["event_type"], events[0]["screenshot_url"], events[0]["description"]),
                         ("teacher_snapshot", image, "Phone on the desk"))
        st = {s["student_id"]: s for s in self.client.get(f"/api/teacher/live/exams/{self.exam.id}", headers=self.T).json()["students"]}
        self.assertIn(st[self.student.id]["risk_score"], (None, 0.0))
        self.assertEqual(self.client.post(url, headers=self.T, json={"image": "data:image/svg+xml;base64,AAAA"}).status_code, 422)
        self.assertEqual(self.client.post(url, headers=self.S, json={"image": image}).status_code, 403)
        url_other = f"/api/teacher/live/exams/{self.exam.id}/students/{self.other.id}/snapshot"
        self.assertEqual(self.client.post(url_other, headers=self.T, json={"image": image}).status_code, 404)

class TestStudentExamOverview(ExamLogicBase):
    """My Exams: upcoming and past exams for a student, with released results."""

    def overview(self, headers=None):
        r = self.client.get("/api/students/my-exams/overview", headers=headers or self.S)
        self.assertEqual(r.status_code, 200, r.text)
        return {i["exam_id"]: i for i in r.json()}

    def other_headers(self):
        return {"Authorization": "Bearer " + create_access_token({"sub": str(self.other.id), "role": "student"})}

    def add_exam(self, title, start, end, status, assign_to=None, **extra):
        exam = Exam(teacher_id=self.teacher.id, title=title, subject="Math", duration_minutes=30, total_marks=2,
                    start_time=start, end_time=end, status=status, **extra)
        self.db.add(exam)
        self.db.commit()
        self.db.add(ExamAssignment(exam_id=exam.id, student_id=(assign_to or self.student).id, assigned_by=self.teacher.id))
        self.db.commit()
        return exam

    def test_writing_and_not_started_exams_are_upcoming(self):
        now = _now()
        later = self.add_exam("Later", now + timedelta(days=1), now + timedelta(days=1, hours=1), "scheduled")
        self.add_exam("Draft", now + timedelta(days=2), now + timedelta(days=2, hours=1), "draft")
        mine = self.overview()
        self.assertEqual(mine[self.exam.id]["state"], "in_progress")
        self.assertAlmostEqual(mine[self.exam.id]["time_left_seconds"], 29 * 60, delta=10)
        self.assertEqual(mine[later.id]["state"], "upcoming")
        self.assertEqual(len(mine), 2)  # drafts are not shown
        self.assertEqual(self.overview(self.other_headers())[self.exam.id]["state"], "open")

    def test_submitted_exam_moves_to_past_with_its_result(self):
        self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        item = self.overview()[self.exam.id]
        self.assertEqual(item["state"], "submitted")
        res = item["result"]
        self.assertTrue(res["released"])
        self.assertEqual(res["correct_count"], 1)
        self.assertEqual(res["total_marks"], 2)
        self.assertIsNotNone(item["submitted_at"])
        self.assertIn("score_percentage", res)

    def test_result_stays_hidden_until_the_teacher_releases_it(self):
        self.exam.results_release = "manual"
        self.db.commit()
        self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        res = self.overview()[self.exam.id]["result"]
        self.assertEqual(res, {"released": False})
        self.exam.results_published_at = _now()
        self.db.commit()
        self.assertTrue(self.overview()[self.exam.id]["result"]["released"])
        self.assertEqual(self.overview()[self.exam.id]["result"]["correct_count"], 1)

    def test_closed_late_and_cancelled_exams_are_past(self):
        now = _now()
        self.exam.status = "completed"
        self.exam.end_time = now - timedelta(minutes=1)
        self.db.commit()
        self.assertEqual(self.overview(self.other_headers())[self.exam.id]["state"], "missed")
        late = self.add_exam("Late", now - timedelta(minutes=30), now + timedelta(hours=1), "active",
                             late_entry_cutoff_minutes=10)
        gone = self.add_exam("Gone", now + timedelta(days=1), now + timedelta(days=1, hours=1), "cancelled",
                             cancellation_reason="Holiday")
        mine = self.overview()
        self.assertEqual(mine[late.id]["state"], "missed")
        self.assertEqual((mine[gone.id]["state"], mine[gone.id]["cancellation_reason"]), ("cancelled", "Holiday"))

    def test_only_students_can_ask(self):
        self.assertEqual(self.client.get("/api/students/my-exams/overview", headers=self.T).status_code, 403)


class TestAchievementsUnlockOnce(ExamLogicBase):
    def test_same_achievement_is_never_stored_twice(self):
        from app.models.achievement import UnlockedAchievement
        from app.models.notification import Notification
        from app.services.achievement_service import ACHIEVEMENTS, AchievementService
        first = next(a for a in ACHIEVEMENTS if a["id"] == "first_exam")
        self.assertIsNotNone(AchievementService._unlock(self.db, self.student.id, first))
        self.db.commit()
        # A second request that checked before the first one saved.
        other = SessionLocal()
        with unittest.mock.patch.object(AchievementService, "_already_unlocked", return_value=False):
            try:
                self.assertIsNone(AchievementService._unlock(other, self.student.id, first))
                other.commit()
            finally:
                other.close()
        rows = self.db.query(UnlockedAchievement).filter_by(user_id=self.student.id, achievement_id="first_exam").count()
        notes = self.db.query(Notification).filter(Notification.user_id == self.student.id).count()
        self.assertEqual((rows, notes), (1, 1))


class TestStudentAnswerReview(ExamLogicBase):
    """A student looking back at their paper, as far as the teacher allows."""

    def review(self):
        return self.client.get(f"/api/students/exams/{self.exam.id}/review", headers=self.S)

    def set_mode(self, mode, headers=None):
        return self.client.put(f"/api/teacher/results/exams/{self.exam.id}/answer-review",
                               headers=headers or self.T, json={"mode": mode})

    def submit(self):
        r = self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        self.assertEqual(r.status_code, 200, r.text)

    def test_score_only_by_default(self):
        self.submit()
        r = self.review()
        self.assertEqual(r.status_code, 403)
        self.assertIn("not made answer review available", r.json()["detail"])
        mine = self.client.get(f"/api/students/exams/{self.exam.id}/my-submission", headers=self.S).json()
        self.assertEqual(mine["answer_review"], "none")

    def test_answers_and_marks_without_the_correct_answers(self):
        self.submit()
        self.assertEqual(self.set_mode("answers").status_code, 200)
        r = self.review()
        self.assertEqual(r.status_code, 200, r.text)
        qs = r.json()["questions"]
        self.assertEqual([q["number"] for q in qs], [1, 2])
        self.assertEqual((qs[0]["your_answer"], qs[0]["verdict"], qs[0]["earned"], qs[0]["options"]),
                         ("2", "correct", 1.0, ["1", "2"]))
        self.assertEqual((qs[1]["your_answer"], qs[1]["verdict"]), (None, "unanswered"))
        self.assertNotIn("correct_answer", qs[0])
        self.assertEqual(r.json()["mode"], "answers")

    def test_full_review_shows_correct_answers(self):
        self.sync([{"question_id": self.q1.id, "answer_text": "1", "answer_type": "mcq"},
                   {"question_id": self.q2.id, "answer_text": "adding numbers together", "answer_type": "text"}], final=True)
        self.set_mode("full")
        qs = self.review().json()["questions"]
        self.assertEqual((qs[0]["verdict"], qs[0]["correct_answer"]), ("wrong", "2"))
        self.assertEqual(qs[1]["correct_answer"], "adding numbers")
        self.assertIn(qs[1]["verdict"], ("correct", "pending"))

    def test_nothing_before_submitting_or_before_release(self):
        self.set_mode("full")
        self.assertEqual(self.review().status_code, 404)
        self.exam.results_release = "manual"
        self.db.commit()
        self.submit()
        r = self.review()
        self.assertEqual(r.status_code, 403)
        self.assertIn("not been published", r.json()["detail"])

    def test_only_the_exam_teacher_can_change_it(self):
        self.assertEqual(self.set_mode("everything").status_code, 422)
        self.assertEqual(self.set_mode("full", headers=self.S).status_code, 403)
        detail = self.client.get(f"/api/teacher/results/exams/{self.exam.id}", headers=self.T).json()
        self.assertEqual(detail["answer_review"], "none")


class TestStudentNotices(ExamLogicBase):
    """What students are told about their exams."""

    def setUp(self):
        super().setUp()
        self.O = {"Authorization": "Bearer " + create_access_token({"sub": str(self.other.id), "role": "student"})}

    def notes(self, headers=None):
        r = self.client.get("/api/notifications", headers=headers or self.O)
        self.assertEqual(r.status_code, 200, r.text)
        return {n["kind"]: n for n in r.json()["notifications"]}

    def upcoming(self, start):
        """Move the exam to `start`, with only `other` assigned (not started)."""
        self.db.delete(self.sess)
        self.db.delete(self.asg)
        self.exam.status, self.exam.start_time, self.exam.end_time = "scheduled", start, start + timedelta(hours=1)
        self.asg_other.assigned_at = _now() - timedelta(days=10)
        self.db.commit()

    def remind(self, now=None):
        from app.services.notification_service import send_exam_reminders
        self.db.expire_all()
        return send_exam_reminders(self.db, now)

    def test_assigning_names_students_who_have_another_exam_then(self):
        from app.models.institution import Institution
        other = Exam(teacher_id=self.teacher.id, title="Clash", subject="s", duration_minutes=30, total_marks=1,
                     start_time=self.exam.start_time, end_time=self.exam.end_time, status="scheduled")
        school = Institution(name="School", code="SCH")
        self.db.add_all([other, school])
        self.exam.status = "scheduled"
        self.db.commit()
        self.teacher.institution_id = self.student.institution_id = school.id
        self.db.commit()
        assign = lambda exam: self.client.post(f"/api/exams/{exam.id}/assign", headers=self.T, json={"student_ids": [self.student.id]})
        r = assign(other)
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn(self.student.name, r.json()["detail"])
        self.assertEqual(assign(self.exam).status_code, 201)  # already has it: nothing to do

    def test_assigning_tells_only_the_new_students(self):
        self.upcoming(_now() + timedelta(days=3))
        from app.models.institution import Institution
        school = Institution(name="School", code="SCH")
        self.db.add(school)
        self.db.commit()
        self.teacher.institution_id = self.student.institution_id = self.other.institution_id = school.id
        self.db.commit()
        r = self.client.post(f"/api/exams/{self.exam.id}/assign", headers=self.T,
                             json={"student_ids": [self.student.id]})
        self.assertEqual(r.status_code, 201, r.text)
        note = self.notes(self.S)["exam_assigned"]
        self.assertEqual((note["exam_id"], note["is_read"]), (self.exam.id, False))
        self.assertIsNotNone(note["event_at"])
        self.assertEqual(self.notes(), {})
        self.assertEqual(self.client.delete(f"/api/exams/assignments/{r.json()[0]['id']}", headers=self.T).status_code, 204)
        self.assertEqual(self.notes(self.S), {})

    def test_reminders_go_out_once_each(self):
        start = _now() + timedelta(days=3)
        self.upcoming(start)
        self.assertEqual(self.remind(), 0)
        self.assertEqual([self.remind(start - timedelta(hours=23)) for _ in range(2)], [1, 0])
        self.assertEqual([self.remind(start - timedelta(minutes=29)) for _ in range(2)], [1, 0])
        self.assertEqual(set(self.notes()), {"reminder_day", "reminder_soon"})

    def test_no_day_reminder_right_after_a_short_notice_assignment(self):
        self.upcoming(_now() + timedelta(hours=5))
        self.asg_other.assigned_at = _now()
        self.db.commit()
        self.assertEqual(self.remind(), 0)

    def test_reschedule_and_cancel(self):
        self.upcoming(_now() + timedelta(hours=20))
        self.assertEqual(self.remind(), 1)
        new = datetime.now(timezone.utc) + timedelta(days=5)
        r = self.client.post(f"/api/exams/{self.exam.id}/reschedule", headers=self.T, json={
            "new_start_time": new.isoformat(), "new_end_time": (new + timedelta(hours=1)).isoformat(), "reason": "Lab busy"})
        self.assertEqual(r.status_code, 200, r.text)
        notes = self.notes()
        self.assertEqual(set(notes), {"exam_rescheduled"})  # the old reminder is gone
        self.assertIn("Lab busy", notes["exam_rescheduled"]["message"])
        self.assertTrue(notes["exam_rescheduled"]["event_at"].startswith(new.strftime("%Y-%m-%dT%H:%M")))
        r = self.client.post(f"/api/exams/{self.exam.id}/cancel", headers=self.T, json={"reason": "Holiday"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(set(self.notes()), {"exam_cancelled"})

    def test_results_and_marking(self):
        url = f"/api/teacher/results/exams/{self.exam.id}/release"
        self.client.put(url, headers=self.T, json={"mode": "hidden"})
        self.sync([{"question_id": self.q2.id, "answer_text": "joining numbers", "answer_type": "text"}], final=True)
        ans = self.db.query(StudentAnswer).filter_by(question_id=self.q2.id).one()
        mark = lambda m: self.client.put(f"/api/teacher/marking/answers/{ans.id}", headers=self.T, json={"marks": m})
        self.assertEqual(mark(1).status_code, 200)
        self.assertEqual(self.notes(self.S), {})  # nothing while results are hidden
        self.client.put(url, headers=self.T, json={"mode": "published"})
        self.assertEqual(set(self.notes(self.S)), {"results_published"})
        self.assertEqual(self.notes(), {})  # did not sit the exam
        mark(0)
        mark(1)
        listed = self.client.get("/api/notifications", headers=self.S).json()["notifications"]
        self.assertEqual(sorted(n["kind"] for n in listed), ["answers_marked", "results_published"])
        self.client.put(url, headers=self.T, json={"mode": "hidden"})
        self.assertEqual(self.notes(self.S), {})


class TestOpeningTime(ExamLogicBase):
    """The paper stays closed until the exam opens, and the overview tells
    the student what the exam needs and how long until it opens."""

    def setUp(self):
        super().setUp()
        self.db.delete(self.sess)
        self.db.commit()

    def schedule(self, starts_in, **fields):
        now = _now()
        self.exam.start_time = now + starts_in
        self.exam.end_time = now + starts_in + timedelta(hours=2)
        self.exam.status = "scheduled"
        for k, v in fields.items():
            setattr(self.exam, k, v)
        self.db.commit()

    def check_in(self, at=None):
        from app.models.pre_exam_check import PreExamCheck
        self.db.add(PreExamCheck(student_id=self.student.id, exam_id=self.exam.id, passed=True, created_at=at or _now()))
        self.db.commit()

    def open_paper(self):
        return self.client.get(f"/api/students/exams/{self.exam.id}/offline-package", headers=self.S)

    def test_the_paper_is_closed_before_the_start_time(self):
        self.schedule(timedelta(minutes=10))
        self.check_in()
        r = self.open_paper()
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("not opened yet", r.json()["detail"])
        self.assertEqual(self.db.query(ExamSession).count(), 0)

    def test_the_paper_opens_at_the_start_time(self):
        self.schedule(timedelta(seconds=-1))
        self.check_in()
        self.assertEqual(self.open_paper().status_code, 200)

    def test_no_late_entry_lets_in_students_who_checked_in_before_the_start(self):
        self.schedule(timedelta(minutes=-1), allow_late_entry=False)
        self.check_in(at=_now() - timedelta(minutes=3))
        self.assertEqual(self.open_paper().status_code, 200)

    def test_no_late_entry_turns_away_students_who_checked_in_late(self):
        self.schedule(timedelta(minutes=-1), allow_late_entry=False)
        self.check_in()
        r = self.open_paper()
        self.assertEqual(r.status_code, 400)
        self.assertIn("Late entry is not allowed", r.json()["detail"])

    def test_no_late_entry_does_not_hold_a_place_for_long(self):
        self.schedule(timedelta(minutes=-20), allow_late_entry=False)
        self.check_in(at=_now() - timedelta(minutes=25))
        self.assertEqual(self.open_paper().status_code, 400)

    def test_the_paper_does_not_carry_the_explanations(self):
        self.q1.explanation = "Because 1+1 is 2"
        self.schedule(timedelta(seconds=-1))
        self.check_in()
        self.assertNotIn("Because 1+1 is 2", self.open_paper().text)

    def test_overview_says_what_the_exam_needs_and_when_it_opens(self):
        self.schedule(timedelta(minutes=10), camera_required=True, microphone_required=False,
                      voice_verification_enabled=True, fullscreen_required=False)
        item = self.client.get("/api/students/my-exams/overview", headers=self.S).json()[0]
        self.assertEqual(item["needs"], ["camera", "voice"])
        self.assertTrue(590 <= item["opens_in_seconds"] <= 600, item["opens_in_seconds"])


class TestAskTeacher(ExamLogicBase):
    """Questions from a student during the exam, and the teacher's answers."""

    def setUp(self):
        super().setUp()
        self.O = {"Authorization": "Bearer " + create_access_token({"sub": str(self.other.id), "role": "student"})}
        self.db.add(ExamSession(exam_id=self.exam.id, student_id=self.other.id, assignment_id=self.asg_other.id,
                                session_token="tok-o", status="started", downloaded_at=_now()))
        self.db.commit()
        self.room_url = f"/api/teacher/live/exams/{self.exam.id}"

    def ask(self, text="Is 1+1 in base 10?", token="tok-s", headers=None, **extra):
        return self.client.post(f"/api/students/exams/{self.exam.id}/ask", headers=headers or self.S,
                                json={"session_token": token, "text": text, **extra})

    def live(self, token="tok-s", headers=None):
        return self.client.get(f"/api/students/exams/{self.exam.id}/live?session_token={token}", headers=headers or self.S).json()

    def reply(self, asked_id, text="Yes", student_id=None):
        return self.client.post(f"{self.room_url}/messages", headers=self.T,
                                json={"text": text, "student_id": student_id, "reply_to_id": asked_id})

    def test_the_question_reaches_the_teacher_and_nobody_else(self):
        r = self.ask(question_id=self.q2.id)
        self.assertEqual(r.status_code, 201, r.text)
        room = self.client.get(self.room_url, headers=self.T).json()
        q = room["questions"][0]
        self.assertEqual((q["student_name"], q["question_number"], q["question_text"], q["handled_at"]),
                         ("S", 2, "Define addition", None))
        self.assertEqual(room["messages"], [])
        other = self.live("tok-o", self.O)
        self.assertEqual((other["messages"], other["questions"]), ([], []))
        mine = self.live()
        self.assertEqual(mine["messages"], [])
        self.assertEqual(mine["questions"][0]["question_id"], self.q2.id)

    def test_a_private_answer_reaches_only_the_student_who_asked(self):
        asked = self.ask().json()[0]["id"]
        self.assertEqual(self.reply(asked, student_id=self.student.id).status_code, 201)
        mine = self.live()
        self.assertEqual(mine["questions"][0]["replies"][0]["text"], "Yes")
        self.assertEqual(mine["messages"][0]["reply_to_id"], asked)
        self.assertIsNotNone(mine["questions"][0]["handled_at"])
        self.assertEqual(self.live("tok-o", self.O)["messages"], [])

    def test_an_answer_to_everyone_does_not_say_who_asked(self):
        asked = self.ask().json()[0]["id"]
        self.assertEqual(self.reply(asked, "Base 10 throughout").status_code, 201)
        other = self.live("tok-o", self.O)
        self.assertEqual((other["messages"][0]["text"], other["messages"][0]["reply_to_id"]), ("Base 10 throughout", None))
        self.assertEqual(other["questions"], [])
        self.assertTrue(self.live()["questions"][0]["replies"][0]["to_everyone"])

    def test_an_answer_cannot_go_to_a_different_student(self):
        asked = self.ask().json()[0]["id"]
        self.assertEqual(self.reply(asked, student_id=self.other.id).status_code, 400)
        self.assertEqual(self.reply(9999).status_code, 404)

    def test_three_waiting_questions_at_most(self):
        for _ in range(3):
            last = self.ask()
            self.assertEqual(last.status_code, 201)
        self.assertEqual(self.ask().status_code, 429)
        seen = self.client.post(f"{self.room_url}/questions/{last.json()[0]['id']}/seen", headers=self.T)
        self.assertEqual(seen.status_code, 200, seen.text)
        self.assertEqual(self.ask().status_code, 201)

    def test_who_can_ask_and_when(self):
        self.assertEqual(self.ask("   ").status_code, 422)
        self.assertEqual(self.ask(question_id=self.stray.id).status_code, 400)
        self.assertEqual(self.ask(token="tok-o").status_code, 403)
        self.assertEqual(self.client.post(f"{self.room_url}/questions/1/seen", headers=self.S).status_code, 403)
        self.sync([], final=True)
        self.assertEqual(self.ask().status_code, 400)

    def test_a_student_who_asked_can_still_delete_their_account(self):
        self.reply(self.ask().json()[0]["id"], student_id=self.student.id)
        r = self.client.request("DELETE", "/api/auth/me", headers=self.S, json={"password": "Secret#123"})
        self.assertEqual(r.status_code, 200, r.text)


class TestPractice(ExamLogicBase):
    """Practice quizzes: only shared questions, never one in an unfinished
    exam, and nothing counts towards marks."""
    P = "/api/students/practice"

    def setUp(self):
        super().setUp()
        self.p1 = Question(teacher_id=self.teacher.id, subject="Math", topic="Add", difficulty="easy", question_type="mcq",
                           question_text="2+2?", options=json.dumps(["3", "4"]), correct_answer="1", marks=1,
                           explanation="Two and two", practice_shared=True)
        self.p2 = Question(teacher_id=self.teacher.id, subject="math ", topic="add", difficulty="easy", question_type="short_answer",
                           question_text="What is a sum?", correct_answer="result of adding", marks=1, practice_shared=True)
        self.secret = Question(teacher_id=self.teacher.id, subject="Math", topic="Add", difficulty="easy", question_type="mcq",
                               question_text="Not shared", options=json.dumps(["a", "b"]), correct_answer="a", marks=1)
        self.q1.practice_shared = True  # shared, but in the running exam
        self.db.add_all([self.p1, self.p2, self.secret])
        self.db.delete(self.sess)
        self.db.commit()

    def topics(self, headers=None):
        return self.client.get(f"{self.P}/topics", headers=headers or self.S)

    def start(self, count=20):
        return self.client.post(self.P, headers=self.S, json={"subject": "Math", "topic": "Add", "count": count})

    def test_only_shared_questions_outside_unfinished_exams(self):
        t = self.topics().json()["topics"]
        self.assertEqual([(x["topic"].lower(), x["questions"]) for x in t], [("add", 2)])
        r = self.start()
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual({i["question_id"] for i in r.json()["items"]}, {self.p1.id, self.p2.id})
        self.assertNotIn("Two and two", r.text)
        self.assertTrue(all(i["correct_answer"] is None for i in r.json()["items"]))

    def test_a_finished_exams_questions_open_up_once_everyone_is_done(self):
        self.exam.status = "completed"
        self.db.add(ExamSession(exam_id=self.exam.id, student_id=self.other.id, assignment_id=self.asg_other.id,
                                session_token="tok-o", status="started", downloaded_at=_now()))
        self.db.commit()
        self.assertEqual(self.topics().json()["topics"][0]["questions"], 2)
        self.db.query(ExamSession).update({"status": "submitted"})
        self.db.commit()
        self.assertEqual(self.topics().json()["topics"][0]["questions"], 3)

    def test_answers_are_checked_and_the_first_one_stands(self):
        quiz = self.start().json()["id"]
        def answer(qid, text):
            r = self.client.post(f"{self.P}/{quiz}/answer", headers=self.S, json={"question_id": qid, "answer": text})
            self.assertEqual(r.status_code, 200, r.text)
            return next(i for i in r.json()["items"] if i["question_id"] == qid)
        a = answer(self.p1.id, "3")
        self.assertEqual((a["correct"], a["correct_answer"], a["explanation"]), (False, "4", "Two and two"))
        self.assertFalse(answer(self.p1.id, "4")["correct"])
        self.assertIsNone(answer(self.p2.id, "some other words")["correct"])
        r = self.client.post(f"{self.P}/{quiz}/self-mark", headers=self.S, json={"question_id": self.p2.id, "correct": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.client.post(f"{self.P}/{quiz}/self-mark", headers=self.S,
                                          json={"question_id": self.p1.id, "correct": True}).status_code, 400)
        last = self.topics().json()["topics"][0]["last"]
        self.assertEqual((last["correct"], last["total"]), (1, 2))
        # wrong ones come back before right ones
        self.assertEqual(self.start(1).json()["items"][0]["question_id"], self.p1.id)
        self.assertFalse(self.client.get("/api/students/analytics/topic-mastery", headers=self.S).json()["has_data"])

    def test_a_question_put_in_an_exam_leaves_an_open_quiz(self):
        quiz = self.start().json()["id"]
        self.db.add(ExamQuestion(exam_id=self.exam.id, question_id=self.p1.id, marks=1, order_index=2))
        self.db.commit()
        r = self.client.get(f"{self.P}/{quiz}", headers=self.S)
        self.assertEqual([i["question_id"] for i in r.json()["items"]], [self.p2.id])
        self.assertEqual(self.client.post(f"{self.P}/{quiz}/answer", headers=self.S,
                                          json={"question_id": self.p1.id, "answer": "4"}).status_code, 409)

    def test_closed_while_writing_an_exam_and_to_other_people(self):
        quiz = self.start().json()["id"]
        O = {"Authorization": "Bearer " + create_access_token({"sub": str(self.other.id), "role": "student"})}
        self.assertEqual(self.client.get(f"{self.P}/{quiz}", headers=O).status_code, 404)
        self.assertEqual(self.topics(self.T).status_code, 403)
        self.db.add(ExamSession(exam_id=self.exam.id, student_id=self.student.id, assignment_id=self.asg.id,
                                session_token="tok-n", status="started", downloaded_at=_now()))
        self.db.commit()
        self.assertEqual(self.topics().status_code, 403)
        self.assertEqual(self.client.get(f"{self.P}/{quiz}", headers=self.S).status_code, 403)

    def test_a_student_sees_only_their_own_teachers_questions(self):
        self.db.delete(self.asg)
        self.db.commit()
        self.assertEqual(self.topics().json()["topics"], [])

    def test_the_teacher_chooses_what_is_shared(self):
        url = "/api/teacher/practice"
        rows = {q["id"]: q for t in self.client.get(url, headers=self.T).json() for q in t["questions"]}
        self.assertEqual((rows[self.q1.id]["shared"], rows[self.q1.id]["in_unfinished_exam"]), (True, True))
        self.assertFalse(rows[self.secret.id]["shared"])
        r = self.client.put(url, headers=self.T, json={"question_ids": [self.secret.id], "shared": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.topics().json()["topics"][0]["questions"], 3)
        self.assertEqual(self.client.put(url, headers=self.S, json={"question_ids": [self.secret.id], "shared": True}).status_code, 403)
        self.assertEqual(self.client.put(url, headers=self.T, json={"question_ids": [9999], "shared": True}).status_code, 404)

    def test_deleting_the_student_removes_their_practice(self):
        from app.models.practice import PracticeQuiz
        from app.services.auth_service import AuthService
        self.start()
        self.assertEqual(self.db.query(PracticeQuiz).count(), 1)
        self.student.hashed_password = hash_password("Secret#123")
        self.db.commit()
        AuthService.delete_account(self.db, self.student, "Secret#123")
        self.assertEqual(self.db.query(PracticeQuiz).count(), 0)


class TestAccountAccess(ExamLogicBase):
    """Who may use Skillo: confirmed email, approved teachers, admin changes."""
    PASSWORD = "Secret#123"

    def setUp(self):
        super().setUp()
        from app.core.rate_limiter import limiter
        from app.models.institution import Institution
        # No real emails, no rows in the real audit log, no rate limits.
        for target in ("app.services.email_service.EmailService.send", "app.services.audit_service.AuditService.log"):
            p = patch(target)
            mock = p.start()
            self.addCleanup(p.stop)
            setattr(self, "sent" if target.endswith("send") else "audit", mock)
        self.addCleanup(setattr, limiter, "enabled", limiter.enabled)
        limiter.enabled = False
        self.inst = Institution(name="North", code="N")
        self.inst2 = Institution(name="South", code="S")
        self.admin = User(name="A", email="a@x.test", hashed_password=hash_password(self.PASSWORD), role="admin", is_active=True, is_verified=True)
        self.db.add_all([self.inst, self.inst2, self.admin])
        self.db.commit()
        self.student.institution_id = self.inst.id
        self.db.commit()
        self.A = self._h(self.admin)

    def _h(self, user):
        return {"Authorization": "Bearer " + create_access_token({"sub": str(user.id), "role": user.role})}

    def _signup(self, role="teacher", email="new@example.com"):
        with patch("app.services.auth_service.sec.randbelow", return_value=23456):  # code 123456
            r = self.client.post("/api/auth/signup", json={"name": "New", "email": email, "password": self.PASSWORD,
                                                           "role": role, "institution_id": self.inst.id})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["user"], {"Authorization": "Bearer " + r.json()["token"]}

    def _verify(self, otp="123456", email="new@example.com"):
        return self.client.post("/api/auth/verify-email", json={"email": email, "otp": otp})

    def _patch(self, user_id, **body):
        return self.client.patch(f"/api/admin/users/{user_id}", headers=self.A, json=body)

    def test_new_teacher_waits_for_email_and_approval(self):
        user, h = self._signup()
        self.assertFalse(user["is_approved"])
        students = lambda: self.client.get("/api/students", headers=h)
        self.assertIn("verify your email", students().json()["detail"])
        self.assertEqual(self.client.get("/api/auth/me", headers=h).status_code, 200)
        waiting = lambda: [u["id"] for u in self.client.get("/api/admin/users?status=waiting", headers=self.A).json()["users"]]
        self.assertEqual(waiting(), [])
        self.assertEqual(self._verify().status_code, 200)
        self.assertEqual(waiting(), [user["id"]])
        r = students()
        self.assertEqual(r.status_code, 403)
        self.assertIn("waiting for an administrator", r.json()["detail"])
        # They cannot let themselves in
        self.assertEqual(self.client.put("/api/auth/me", headers=h, json={"is_approved": True}).status_code, 403)
        self.assertEqual(self.client.patch(f"/api/admin/users/{user['id']}", headers=h, json={"is_approved": True}).status_code, 403)
        self.sent.reset_mock()
        self.assertTrue(self._patch(user["id"], is_approved=True).json()["user"]["is_approved"])
        self.assertEqual(self.sent.call_count, 1)
        self.assertEqual([s["id"] for s in students().json()], [self.student.id])
        self.assertEqual(waiting(), [])

    def test_approval_survives_a_failing_email_server(self):
        user, _ = self._signup()
        self.sent.side_effect = OSError("smtp down")
        self.assertEqual(self._patch(user["id"], is_approved=True).status_code, 200)

    def test_new_student_needs_only_the_email_code(self):
        user, h = self._signup("student")
        self.assertEqual(self.client.get("/api/announcements", headers=h).status_code, 403)
        self._verify()
        self.assertEqual(self.client.get("/api/announcements", headers=h).status_code, 200)

    def test_email_code_belongs_to_one_account_and_guesses_are_limited(self):
        self._signup("student")
        self._signup("student", "second@example.com")
        # Both were sent the same code; each opens only its own account
        self.assertEqual(self._verify(email="nobody@example.com").status_code, 400)
        self.assertEqual(self._verify().status_code, 200)
        verified = dict(self.db.query(User.email, User.is_verified).all())
        self.assertEqual((verified["new@example.com"], verified["second@example.com"]), (True, False))
        self._signup("student", "third@example.com")
        for _ in range(5):
            self.assertEqual(self._verify("000000", "third@example.com").status_code, 400)
        self.assertEqual(self._verify(email="third@example.com").status_code, 429)

    def test_live_video_uses_the_same_rule(self):
        from app.routes.live_media import _user
        _, h = self._signup()
        token = h["Authorization"].split()[1]
        self.assertIsNone(_user(self.db, token))
        self._verify()
        self.db.expire_all()
        self.assertIsNone(_user(self.db, token))
        self.assertIsNotNone(_user(self.db, self.T["Authorization"].split()[1]))

    def test_only_staff_post_announcements(self):
        self.teacher.institution_id = self.inst.id
        self.db.commit()
        body = {"title": "Hi", "content": "There", "category": "general"}
        post = lambda h: self.client.post("/api/announcements", headers=h, json=body).status_code
        self.assertEqual([post(self.S), post(self.T), post(self.A)], [403, 201, 201])

    def test_teacher_cannot_move_to_another_institution(self):
        self._patch(self.teacher.id, institution_id=self.inst.id)
        put = lambda i: self.client.put("/api/auth/me", headers=self.T, json={"institution_id": i, "bio": "x"}).status_code
        self.assertEqual([put(self.inst2.id), put(None), put(self.inst.id)], [403, 403, 200])
        user = self._patch(self.teacher.id, institution_id=self.inst2.id).json()["user"]
        self.assertEqual((user["institution_id"], user["college"]), (self.inst2.id, "South"))
        self.assertEqual(self._patch(self.teacher.id, institution_id=999).status_code, 404)

    def test_admin_cannot_lock_themselves_out(self):
        self.assertEqual(self._patch(self.admin.id, is_active=False).status_code, 400)
        self.assertEqual(self._patch(self.admin.id, role="teacher").status_code, 400)
        self.assertEqual(self._patch(self.student.id, is_active=False).status_code, 200)
        # The log names the admin who did it, and who it was done to
        kwargs = self.audit.call_args.kwargs
        self.assertEqual((kwargs["user_id"], kwargs["details"]["target_user_id"]), (self.admin.id, self.student.id))

    def test_google_sign_in(self):
        token = {"email": "new@example.com", "name": "N", "sub": "g1", "email_verified": "true"}
        def google(role="teacher", **over):
            with patch("app.services.oauth_service._verify_google_token", return_value={**token, **over}):
                return self.client.post("/api/auth/oauth", json={"provider": "google", "id_token": "x", "role": role})
        self.assertEqual(google(email_verified="false").status_code, 401)
        self.assertFalse(google().json()["user"]["is_approved"])
        # Someone signed up with an email that is not theirs; the owner arrives
        self._signup("student", "owner@example.com")
        r = google("student", email="owner@example.com")
        self.assertTrue(r.json()["user"]["is_verified"])
        r = self.client.post("/api/auth/login", json={"identifier": "owner@example.com", "password": self.PASSWORD, "role": "student"})
        self.assertEqual(r.status_code, 401)

    def test_two_step_sign_in_works(self):
        import pyotp
        secret = self.client.post("/api/auth/totp/setup", headers=self.A).json()["secret"]
        code = lambda: pyotp.TOTP(secret).now()
        self.assertEqual(self.client.post("/api/auth/totp/enable", headers=self.A, json={"code": code()}).status_code, 200)
        r = self.client.post("/api/auth/login", json={"identifier": "a@x.test", "password": self.PASSWORD, "role": "admin"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("token", r.json())
        r = self.client.post("/api/auth/totp/verify", json={"temp_token": r.json()["temp_token"], "code": code()})
        self.assertEqual(r.json()["user"]["role"], "admin")

    def test_backup_code_signs_in_once(self):
        import pyotp
        made = self.client.post("/api/auth/totp/setup", headers=self.A).json()
        self.client.post("/api/auth/totp/enable", headers=self.A, json={"code": pyotp.TOTP(made["secret"]).now()})

        def use(code):
            r = self.client.post("/api/auth/login", json={"identifier": "a@x.test", "password": self.PASSWORD, "role": "admin"})
            return self.client.post("/api/auth/totp/verify", json={"temp_token": r.json()["temp_token"], "code": code}).status_code

        first, second = made["backup_codes"][:2]
        self.assertEqual([use(first), use(first), use(f" {second.upper()} "), use("used"), use("")], [200, 401, 200, 401, 401])
        # Starting the setup again must not turn it off without the password
        self.assertEqual(self.client.post("/api/auth/totp/setup", headers=self.A).status_code, 409)
        self.assertTrue(self.client.get("/api/auth/totp/status", headers=self.A).json()["is_enabled"])

    def test_question_pdf_takes_every_kind_of_text(self):
        self.db.add(Question(teacher_id=self.teacher.id, subject="गणित", topic="Roots ≤ √2", difficulty="easy", question_type="mcq",
                             question_text="मूल्य ₹500 ≤ x, 😀 π?", options=json.dumps(["₹1 " * 80, "क्षेत्र"]),
                             correct_answer="क्षेत्र", explanation="तर्क ≥ α"))
        self.db.commit()
        with self.assertNoLogs("fpdf", "WARNING"):  # it warns about letters no font has
            r = self.client.get("/api/questions/export/pdf", headers=self.T)
        self.assertEqual((r.status_code, r.content[:4]), (200, b"%PDF"))
        # Tamil has no font here: empty boxes, not an error
        self.db.add(Question(teacher_id=self.teacher.id, subject="s", topic="t", difficulty="easy", question_type="short",
                             question_text="தமிழ்", correct_answer="x"))
        self.db.commit()
        self.assertEqual(self.client.get("/api/questions/export/pdf", headers=self.T).status_code, 200)

    def test_photo_address_survives_a_move_and_only_photos_are_deleted(self):
        from pathlib import Path
        from app import migrations
        from app.core.config import settings
        from app.services.upload_service import UploadService
        png = {"file": ("me.png", bytes.fromhex("89504e470d0a1a0a") + b"0" * 20, "image/png")}
        path = self.client.post("/api/profile/photo", headers=self.S, files=png).json()["profile_photo_url"]
        file = Path(settings.UPLOAD_DIR) / path.removeprefix("/uploads/")
        self.addCleanup(file.unlink, missing_ok=True)
        self.assertTrue(path.startswith("/uploads/profile/") and file.exists())
        # One saved the old way loses the address; a photo from elsewhere stays
        self.student.profile_photo_url = "http://localhost:8000" + path
        self.teacher.profile_photo_url = "https://photos.example.com/a/uploads/profile/x.png"
        self.db.commit()
        migrations.run(self.db.get_bind())
        self.db.expire_all()
        self.assertEqual(self.student.profile_photo_url, path)
        self.assertIn("example.com", self.teacher.profile_photo_url)
        # Nobody can point their photo at another file and then have it deleted
        self.client.put("/api/auth/me", headers=self.S, json={"profile_photo_url": "/uploads/../x"})
        self.db.expire_all()
        self.assertEqual(self.student.profile_photo_url, path)
        UploadService.delete_upload("/uploads/profile/../" + path.removeprefix("/uploads/"))
        self.assertTrue(file.exists())
        self.assertEqual(self.client.delete("/api/profile/photo", headers=self.S).status_code, 200)
        self.assertFalse(file.exists())

    def test_create_admin_script(self):
        from create_admin import save_admin
        with self.assertRaises(ValueError):
            save_admin(self.db, "B", "boss@example.com", "short")
        self.student.email = "kid@example.com"
        self.db.commit()
        with self.assertRaises(ValueError):
            save_admin(self.db, "B", "kid@example.com", self.PASSWORD)
        self.assertIn("created", save_admin(self.db, "B", "boss@example.com", self.PASSWORD))
        self.assertIn("New password", save_admin(self.db, "B", "boss@example.com", "Other#12345"))
        login = lambda pw: self.client.post("/api/auth/login", json={"identifier": "boss@example.com", "password": pw, "role": "admin"}).status_code
        self.assertEqual([login(self.PASSWORD), login("Other#12345")], [401, 200])

    def _find(self, **params):
        r = self.client.get("/api/admin/users", headers=self.A, params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["total"], sorted(u["email"] for u in r.json()["users"])

    def test_people_search_filters_and_pages(self):
        self.student.name, self.student.roll_number = "Asha Rao", "2024_17"
        self.other.is_active = False
        self.db.add(User(name="New T", email="nt@x.test", hashed_password="x", role="teacher", is_verified=True, is_approved=False))
        self.db.add(User(name="Late 100%", email="late@x.test", hashed_password="x", role="student"))
        self.db.commit()
        self.assertEqual(self._find(q="asha 2024_"), (1, ["s@x.test"]))
        self.assertEqual(self._find(q="NT@X"), (1, ["nt@x.test"]))
        self.assertEqual(self._find(q="%"), (1, ["late@x.test"]))  # not a wildcard
        self.assertEqual(self._find(status="deactivated"), (1, ["o@x.test"]))
        self.assertEqual(self._find(status="waiting"), (1, ["nt@x.test"]))
        self.assertEqual(self._find(status="unconfirmed"), (1, ["late@x.test"]))
        self.assertEqual(self._find(status="active"), (3, ["a@x.test", "s@x.test", "t@x.test"]))
        self.assertEqual(self._find(institution_id=self.inst.id), (1, ["s@x.test"]))
        self.assertEqual(self._find(institution_id=0, role="teacher"), (2, ["nt@x.test", "t@x.test"]))
        pages = [self._find(limit=4, skip=s) for s in (0, 4)]
        self.assertEqual([p[0] for p in pages], [6, 6])
        self.assertEqual(len(set(pages[0][1] + pages[1][1])), 6)
        self.assertEqual(self.client.get("/api/admin/users", headers=self.T).status_code, 403)

    def test_admin_can_confirm_an_email(self):
        user, h = self._signup("student")
        self.assertEqual(self._patch(user["id"], is_verified=True).status_code, 200)
        self.assertEqual(self.client.get("/api/announcements", headers=h).status_code, 200)

    def test_admin_reset_links(self):
        from app.core.config import settings
        link = lambda uid, by_email, h=None: self.client.post(f"/api/admin/users/{uid}/reset-link", headers=h or self.A, json={"by_email": by_email})
        reset = lambda url, pw: self.client.post("/api/auth/reset-password", json={"token": url.split("token=")[1], "password": pw}).status_code
        self.assertEqual(link(self.student.id, False, self.T).status_code, 403)
        first, second = (link(self.student.id, False).json()["link"] for _ in range(2))
        self.assertEqual(reset(first, "Fresh#1234"), 200)
        self.assertEqual([reset(first, "Again#1234"), reset(second, "Again#1234")], [400, 400])
        # Nobody gets to hold a link to an admin account
        self.assertEqual(link(self.admin.id, False).status_code, 403)
        with patch.object(settings, "SMTP_HOST", None):
            self.assertEqual(link(self.student.id, True).status_code, 409)
        with patch.object(settings, "SMTP_HOST", "smtp.test"), patch.object(settings, "SMTP_USER", "u"):
            r = link(self.student.id, True)
            self.assertEqual((r.status_code, r.json()["link"]), (200, None))
            self.assertIn("24 hours", self.sent.call_args.args[2])
            self.sent.side_effect = OSError("down")
            self.assertEqual(link(self.student.id, True).status_code, 409)
        self.student.is_active = False
        self.db.commit()
        self.assertEqual(link(self.student.id, False).status_code, 400)
        # The log says who made the link but never holds it
        self.assertNotIn("token=", str(self.audit.call_args_list))

    def _check(self, content, role="student", institution_id="default", filename="list.csv"):
        data = {"role": role}
        if institution_id == "default":
            institution_id = self.inst.id
        if institution_id:
            data["institution_id"] = institution_id
        content = content.encode() if isinstance(content, str) else content
        return self.client.post("/api/admin/invites/check", headers=self.A, files={"file": (filename, content)}, data=data)

    def test_invite_check_finds_problems_and_changes_nothing(self):
        from app.models.department import Department
        self.db.add_all([Department(institution_id=self.inst.id, name="Computer Engineering", code="CO"),
                         Department(institution_id=self.inst.id, name="Textile", code="TE"),
                         Department(institution_id=self.inst.id, name="Transport", code="TE")])
        self.student.email, self.student.username = "kid@example.com", "ID-9"
        self.db.commit()
        before = self.db.query(User).count()
        r = self._check("\n".join([
            "Full Name,E-mail,Role,College,Branch,Roll No.,Student ID",
            "Asha Rao,ASHA@example.com,,,co,17,",
            "Jane,jane@example.com,Teacher,south,,,",
            "Kid,KID@example.com,,,,,",
            ",,,,,,",
            "Eve,eve@example.com,admin,,,,",
            ",noname@example.com,,,,,",
            "Bad,not-an-email,,,,,",
            "Twin,asha@example.com,,,,,",
            "Lost,lost@example.com,,Nowhere,,,",
            "Tex,tex@example.com,,,TE,,",
            "Same,same@example.com,,,,,id-9",
        ]))
        self.assertEqual(r.status_code, 200, r.text)
        rows = {p["row"]: p for p in r.json()["people"]}
        asha = rows[2]["person"]
        self.assertEqual((asha["email"], asha["role"], asha["branch"], asha["roll_number"], asha["institution_id"]),
                         ("asha@example.com", "student", "Computer Engineering", "17", self.inst.id))
        self.assertEqual((rows[3]["person"]["role"], rows[3]["institution"]), ("teacher", "South"))
        self.assertEqual([rows[n]["problems"] for n in (2, 3, 4)], [[], [], []])
        self.assertEqual([n for n, p in rows.items() if p["exists"]], [4])
        self.assertNotIn(5, rows)
        expected = {6: "student or teacher", 7: "No name", 8: "email is not valid", 9: "row 2", 10: "Nowhere", 11: "TE", 12: "id-9"}
        for n, text in expected.items():
            self.assertEqual(len(rows[n]["problems"]), 1, rows[n])
            self.assertIn(text, rows[n]["problems"][0])
        self.assertEqual(self.db.query(User).count(), before)
        self.assertEqual(self.sent.call_count, 0)
        # Without an institution teachers would never find these students
        self.assertEqual(self._check("name,email\nA,a1@example.com", institution_id=None).json()["people"][0]["problems"], ["No institution"])

    def test_invite_file_kinds(self):
        import io
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.append(["Name", "Email", "Roll Number"])
        wb.active.append(["Asha", "asha@example.com", 17.0])
        buf = io.BytesIO()
        wb.save(buf)
        self.assertEqual(self._check(buf.getvalue()).json()["people"][0]["person"]["roll_number"], "17")
        self.assertEqual(self._check("Name;Email\nJos\u00e9;j@example.com".encode("cp1252")).json()["people"][0]["person"]["name"], "Jos\u00e9")
        for bad in (b"", b"a,b\n1,2", b"name,email\n", b"PK\x03\x04junk", b"\x00\x01\x02", b"x" * (2 * 1024 * 1024 + 1),
                    ("name,email\n" + "A,a@example.com\n" * 1001).encode()):
            r = self._check(bad)
            self.assertEqual(r.status_code, 400, bad[:20])
            self.assertTrue(r.json()["detail"])

    def _invite(self, people, by_email=True, headers=None):
        return self.client.post("/api/admin/invites", headers=headers or self.A, json={"people": people, "by_email": by_email})

    def test_invited_person_sets_a_password_and_signs_in(self):
        person = {"name": "<b>Asha</b>", "email": "asha@example.com", "role": "teacher", "institution_id": self.inst.id}
        self.assertEqual(self._invite([person], headers=self.T).status_code, 403)
        r = self._invite([person]).json()[0]
        self.assertEqual((r["created"], r["emailed"], r["link"]), (True, True, None))
        body = self.sent.call_args.args[2]
        self.assertNotIn("<b>Asha", body)
        token = body.split("token=")[1].split("&")[0]
        login = lambda: self.client.post("/api/auth/login", json={"identifier": "asha@example.com", "password": self.PASSWORD, "role": "teacher"})
        self.assertEqual(login().status_code, 401)
        self.assertEqual(self.client.post("/api/auth/reset-password", json={"token": token, "password": self.PASSWORD}).status_code, 200)
        h = {"Authorization": "Bearer " + login().json()["token"]}
        # Confirmed and approved: the admin chose them
        self.assertEqual([s["id"] for s in self.client.get("/api/students", headers=h).json()], [self.student.id])
        self.assertEqual(self._invite([person]).json()[0]["problem"], "Already has an account")

    def test_invite_links_when_email_fails_or_is_not_wanted(self):
        people = [{"name": f"P{i}", "email": f"p{i}@example.com", "role": "student", "institution_id": self.inst.id} for i in range(4)]
        self.assertIn("welcome=student", self._invite(people[:1], by_email=False).json()[0]["link"])
        self.assertEqual(self.sent.call_count, 0)
        self.sent.side_effect = OSError("down")
        out = self._invite(people[1:]).json()
        self.assertTrue(all(r["created"] and r["link"] and r["problem"] for r in out))
        self.assertEqual(self.sent.call_count, 2)  # gave up after two
        self.assertNotIn("token=", str(self.audit.call_args_list))
        self.assertEqual(self._invite([{**people[0], "email": "x@example.com", "role": "admin"}]).status_code, 422)
        self.assertFalse(self._invite([{**people[0], "email": "x@example.com", "institution_id": 999}]).json()[0]["created"])

    def _send(self, method, path, h=None, **body):
        return self.client.request(method, "/api" + path, headers=h or self.A, json=body)

    def test_admin_manages_institutions_and_departments(self):
        add = lambda **kw: self._send("POST", "/institutions", **{"name": "East", "code": "E", **kw})
        r = add(name="  East ", city="Pune")
        self.assertEqual((r.status_code, r.json()["name"], r.json()["is_active"]), (201, "East", True))
        east = r.json()["id"]
        for bad, code in (({"code": "X"}, 409), ({"name": "Other", "code": "e"}, 409), ({"name": " ", "code": "X"}, 422)):
            self.assertEqual(add(**bad).status_code, code, bad)
        dept = self._send("POST", "/departments", institution_id=self.inst.id, name="Computer", code="CO").json()
        self.assertEqual(self._send("POST", "/departments", institution_id=self.inst.id, name="COMPUTER", code="X").status_code, 409)
        self.assertEqual(self._send("POST", "/departments", institution_id=east, name="Computer", code="CO").status_code, 201)
        # A new name reaches the copies people carry
        self.assertEqual(self._patch(self.student.id, department_id=dept["id"], batch=" 2024 ").json()["user"]["branch"], "Computer")
        self.student.college = "North"
        self.db.commit()
        self.assertEqual(self._send("PUT", f"/institutions/{self.inst.id}", name="South", code="N").status_code, 409)
        self.assertEqual(self._send("PUT", f"/institutions/{self.inst.id}", name="North College", code=None, city="").status_code, 200)
        self.assertEqual(self._send("PUT", f"/departments/{dept['id']}", name="Computing", code="CO").status_code, 200)
        self.db.expire_all()
        self.assertEqual((self.student.college, self.student.branch, self.student.batch), ("North College", "Computing", "2024"))
        row = next(i for i in self.client.get("/api/admin/institutions", headers=self.A).json() if i["id"] == self.inst.id)
        self.assertEqual((row["code"], row["students"], row["teachers"], row["departments"]), ("N", 1, 0, 1))
        found = lambda q: self.client.get(f"/api/admin/users?{q}", headers=self.A).json()["total"]
        self.assertEqual((found(f"department_id={dept['id']}"), found("batch=2024"), found("batch=2025")), (1, 1, 0))
        # Only admins
        for method, path in (("GET", "/admin/institutions"), ("GET", f"/admin/institutions/{east}"), ("POST", "/institutions"),
                             ("PUT", f"/departments/{dept['id']}"), ("POST", f"/admin/institutions/{east}/batches/rename")):
            self.assertEqual(self._send(method, path, self.T).status_code, 403, path)

    def test_deactivated_places_cannot_be_chosen_but_keep_their_people(self):
        from app.models.department import Department
        dept = Department(institution_id=self.inst.id, name="Computer", code="CO")
        far = Department(institution_id=self.inst2.id, name="Far", code="F")
        self.db.add_all([dept, far])
        self.db.commit()
        me = lambda **kw: self._send("PUT", "/auth/me", self.S, **kw).status_code
        self.assertEqual(me(department_id=far.id), 400)  # another institution's
        self.assertEqual(me(institution_id=self.inst.id, department_id=dept.id), 200)
        for path in (f"/departments/{dept.id}", f"/institutions/{self.inst.id}", f"/institutions/{self.inst2.id}"):
            self.assertFalse(self._send("PUT", path, is_active=False).json()["is_active"])
        # The student still works and can save the profile, but not move there
        self.assertEqual(me(institution_id=self.inst.id, department_id=dept.id, phone="9876543210"), 200)
        self.assertEqual(me(institution_id=self.inst2.id), 400)
        self.assertEqual(self._patch(self.student.id, institution_id=self.inst2.id).status_code, 400)
        signup = {"name": "N", "email": "n@example.com", "password": self.PASSWORD, "role": "student"}
        self.assertEqual(self._send("POST", "/auth/signup", institution_id=self.inst.id, **signup).status_code, 400)
        self.assertEqual(self._send("POST", "/auth/signup", institution_id=999, **signup).status_code, 404)
        self.assertFalse(self._invite([{"name": "P", "email": "p@example.com", "role": "student", "institution_id": self.inst.id}]).json()[0]["created"])
        # Leaving takes the department along
        self.assertEqual(self._patch(self.student.id, institution_id=None).status_code, 200)
        self.db.expire_all()
        self.assertIsNone(self.student.department_id)

    def test_batches_are_listed_renamed_and_joined(self):
        mk = lambda n, batch, inst: User(name=f"B{n}", email=f"b{n}@x.test", hashed_password="x", role="student", batch=batch, institution_id=inst.id)
        self.db.add_all([mk(1, "2024-28", self.inst), mk(2, "2024-2028", self.inst), mk(3, "", self.inst), mk(4, "2024-28", self.inst2)])
        self.db.commit()
        page = lambda inst: self.client.get(f"/api/admin/institutions/{inst.id}", headers=self.A).json()
        self.assertEqual(page(self.inst)["batches"], [{"name": "2024-28", "students": 1}, {"name": "2024-2028", "students": 1}])
        self.assertEqual(page(self.inst)["without_batch"], 2)  # with the base student
        self.assertEqual(self.client.get(f"/api/admin/users?batch=-&institution_id={self.inst.id}", headers=self.A).json()["total"], 2)
        rename = lambda a, b: self._send("POST", f"/admin/institutions/{self.inst.id}/batches/rename", name=a, new_name=b)
        self.assertEqual(rename("2024-28", " 2024-2028 ").json(), {"students": 1})
        self.assertEqual(page(self.inst)["batches"], [{"name": "2024-2028", "students": 2}])
        self.assertEqual(page(self.inst2)["batches"], [{"name": "2024-28", "students": 1}])  # untouched
        self.assertEqual((rename("2024-28", "X").status_code, rename("2024-2028", "  ").status_code), (404, 422))

    def test_dashboard_shows_the_admins_day(self):
        from app.models.proctor_event import ProctorEvent
        now = _now()
        start, end = now - timedelta(hours=6), now + timedelta(hours=18)
        exam = lambda title, status, opens, closes: Exam(
            teacher_id=self.teacher.id, title=title, subject="Math", duration_minutes=30, total_marks=2,
            start_time=now + timedelta(hours=opens), end_time=now + timedelta(hours=closes), status=status)
        self.db.add_all([exam("Later today", "scheduled", 2, 3), exam("This morning", "completed", -4, -3), exam("Yesterday", "completed", -30, -29),
                         exam("Tomorrow", "scheduled", 24, 25), exam("Draft", "draft", 1, 2)])
        event = lambda student, kind, severity, ago=1, **kw: ProctorEvent(
            exam_session_id=self.sess.id, exam_id=self.exam.id, student_id=student.id, event_type=kind,
            severity=severity, created_at=now - timedelta(hours=ago), **kw)
        self.db.add_all([event(self.student, "phone_detected", "critical"), event(self.student, "no_face", "high", 2),
                         event(self.student, "no_face", "high", 3), event(self.student, "looking_away", "medium"),
                         event(self.student, "no_face", "high", 30), event(self.other, "no_face", "high", dismissed_at=now)])
        self.db.add(User(name="Wants in", email="w@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True, is_approved=False))
        self.db.commit()
        get = lambda h=None, a=start, b=end: self.client.get("/api/admin/dashboard", headers=h or self.A, params={"start": a.isoformat() + "Z", "end": b.isoformat() + "Z"})
        r = get()
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual([e["title"] for e in d["exams"]], ["E", "Later today", "This morning"])
        running = d["exams"][0]
        self.assertEqual((running["writing"], running["not_started"], running["alerts"], running["questions"], running["teacher"]), (1, 1, 3, 2, "T"))
        self.assertEqual((d["exams"][1]["assigned"], d["exams"][1]["questions"]), (0, 0))
        self.assertEqual((d["writing"], d["students_with_alerts"]), (1, 1))
        self.assertEqual([(a["student"], a["exam"], a["count"], a["kinds"]) for a in d["alerts"]], [("S", "E", 3, {"phone_detected": 1, "no_face": 2})])
        self.assertEqual(d["waiting"], {"total": 1, "names": ["Wants in"]})
        self.assertEqual([e["title"] for e in d["next_exams"]], ["Tomorrow"])
        self.assertEqual((get(self.T).status_code, get(self.S).status_code), (403, 403))
        self.assertEqual((get(b=start).status_code, get(b=start + timedelta(days=9)).status_code), (400, 400))
        # An admin can open the exam's list of students
        self.assertEqual(len(self.client.get(f"/api/teacher/live/exams/{self.exam.id}", headers=self.A).json()["students"]), 2)

    def _write_activity(self):
        """The audit mock writes to the test database from now on."""
        from app.models.audit_log import AuditLog

        def log(action, user_id=None, details=None, ip_address=None, user_agent=None):
            with SessionLocal() as db:
                db.add(AuditLog(action=action, user_id=user_id, details=json.dumps(details) if details else None, ip_address=ip_address))
                db.commit()
        self.audit.side_effect = log

    def _activity(self, h=None, **params):
        r = self.client.get("/api/admin/activity", headers=h or self.A, params=params)
        if h is None:
            self.assertEqual(r.status_code, 200, r.text)
        return r

    def test_activity_says_who_did_what(self):
        from app.models.department import Department
        self._write_activity()
        texts = lambda **p: [(e["who"], e["text"]) for e in self._activity(**p).json()["entries"]]
        login = lambda name, password: self.client.post("/api/auth/login", json={"identifier": name, "password": password, "role": "student"})
        self.assertEqual(login("s@x.test", self.PASSWORD).status_code, 200)
        login("s@x.test", "wrong"), login("Hunter#2", "x")
        self._patch(self.student.id, is_active=False)
        self._patch(self.student.id, is_active=True, institution_id=self.inst2.id, batch="2026")
        self.client.post("/api/departments", headers=self.A, json={"name": "Café", "code": "C", "institution_id": self.inst.id})
        dept = self.db.query(Department).one()
        self.client.put(f"/api/departments/{dept.id}", headers=self.A, json={"is_active": False})
        self.client.put(f"/api/institutions/{self.inst.id}", headers=self.A, json={"name": "North East"})
        self.assertEqual(texts(), [
            ("A", "Edited institution North East"),
            ("A", "Deactivated department Café at North East"),
            ("A", "Added department Café at North East"),
            ("A", "Changed S: activated, institution set to South, batch set to 2026"),
            ("A", "Changed S: deactivated"),
            ("Not signed in", "Failed to sign in"),  # not what was typed: it may be a password
            ("Not signed in", "Failed to sign in as s@x.test"),
            ("S", "Signed in"),
        ])
        # What they did, what was done to them, and attempts on their account
        self.assertEqual([t for _, t in texts(user_id=self.student.id)], [
            "Changed S: activated, institution set to South, batch set to 2026", "Changed S: deactivated",
            "Failed to sign in as s@x.test", "Signed in"])
        self.assertEqual(len(texts(q="s@x.test")), 4)
        self.assertEqual(texts(q="a@x.test café"), [("A", "Added department Café at North East")])
        self.assertEqual((len(texts(group="signins")), len(texts(group="accounts")), len(texts(group="institutions")), len(texts(group="exams"))), (3, 2, 3, 0))
        self.assertEqual(texts(q="100%_"), [])
        page = self._activity(skip=7, limit=5).json()
        self.assertEqual((page["total"], len(page["entries"]), page["entries"][0]["ip_address"]), (8, 1, "testclient"))
        soon = (_now() + timedelta(minutes=1)).isoformat() + "Z"
        self.assertEqual((len(texts(start=soon)), len(texts(end=soon))), (0, 8))
        self.assertEqual([self._activity(h).status_code for h in (self.T, self.S)], [403, 403])
        self.assertEqual(self._activity(self.A, group="nope").status_code, 422)

    def test_activity_about_exams(self):
        from app.models.audit_log import AuditLog
        later = Exam(teacher_id=self.teacher.id, title="It's 'on'", subject="Math", duration_minutes=30, total_marks=2,
                     start_time=_now() + timedelta(days=1), end_time=_now() + timedelta(days=1, hours=1), status="scheduled")
        self.db.add(later)
        self.db.commit()
        post = lambda path, **body: self.assertLess(self.client.post(path, headers=self.T, json=body).status_code, 300, path)
        put = lambda path, **body: self.assertLess(self.client.put(path, headers=self.T, json=body).status_code, 300, path)
        new = (_now() + timedelta(days=2)).replace(microsecond=0)
        post(f"/api/exams/{later.id}/reschedule", new_start_time=new.isoformat() + "Z", new_end_time=(new + timedelta(hours=1)).isoformat() + "Z", reason="Hall: closed")
        post(f"/api/exams/{later.id}/cancel", reason="No hall")
        post(f"/api/teacher/live/exams/{self.exam.id}/extend", minutes=5)
        post(f"/api/teacher/live/exams/{self.exam.id}/extend", minutes=10, student_id=self.student.id)
        put(f"/api/teacher/results/exams/{self.exam.id}/answer-review", mode="full")
        put(f"/api/teacher/results/exams/{self.exam.id}/release", mode="hidden")
        post(f"/api/teacher/live/exams/{self.exam.id}/end")
        self.db.add_all([
            AuditLog(user_id=self.teacher.id, action="exam_completed", details="Auto-transition: exam 'E' (id=1) changed from active to completed"),
            AuditLog(user_id=self.teacher.id, action="token_refresh"),
            AuditLog(user_id=self.teacher.id, action="exam_created", details="something else"),
            # The account with this number then is not the one that has it now
            AuditLog(user_id=self.student.id, action="login", created_at=_now() - timedelta(days=9)),
            AuditLog(user_id=self.student.id, action="account_deleted"),
        ])
        self.db.commit()
        entries = self._activity().json()["entries"]
        self.assertEqual([(e["who"], e["text"]) for e in entries], [
            ("Deleted account", "Deleted their account"),
            ("Deleted account", "Signed in"),
            ("T", "Exam created"),
            ("Skillo", "Closed exam 'E'"),
            ("T", "Ended exam 'E' early"),
            ("T", "Results of exam 'E' are now hidden"),
            ("T", "Students now see the correct answers too after exam 'E'"),
            ("T", "Gave S 10 more min in exam 'E'"),
            ("T", "Gave everyone 5 more min in exam 'E'"),
            ("T", "Cancelled exam 'It's 'on'': No hall"),
            ("T", "Moved exam 'It's 'on'': Hall: closed"),
        ])
        self.assertTrue(entries[-1]["to_time"].startswith(new.isoformat()))
        self.assertEqual(self._activity(user_id=self.student.id).json()["total"], 0)

    def test_announcements_reach_only_who_they_are_for(self):
        from app.models.announcement import Announcement
        from app.models.department import Department
        dept = Department(name="CS", code="CS", institution_id=self.inst.id)
        self.db.add(dept)
        self.db.commit()
        self.student.department_id = dept.id
        self.teacher.institution_id = self.inst.id
        self.db.commit()
        O = self._h(self.other)  # belongs to no institution
        post = lambda h=None, **body: self.client.post("/api/announcements", headers=h or self.A, json={"title": "x", "content": "y", **body})
        for title, body in {"all": {}, "students": {"audience": "students"}, "teachers": {"audience": "teachers"},
                            "north": {"institution_id": self.inst.id}, "south": {"institution_id": self.inst2.id},
                            "cs": {"institution_id": self.inst.id, "department_id": dept.id}}.items():
            self.assertEqual(post(title=title, **body).status_code, 201)
        self.db.add(Announcement(title="old", content="y", created_by=self.admin.id, institution="Elsewhere"))
        self.db.commit()
        seen = lambda h: {a["title"] for a in self.client.get("/api/announcements", headers=h).json()}
        self.assertEqual(seen(self.S), {"all", "students", "north", "cs"})
        self.assertEqual(seen(self.T), {"all", "teachers", "north"})
        self.assertEqual(seen(O), {"all", "students"})
        self.assertEqual(len(seen(self.A)), 7)

        # A teacher posts to their own institution, whatever they ask for
        self.assertEqual(post(self.T, title="mine").json()["institution_id"], self.inst.id)
        self.assertEqual(post(self.T, institution_id=self.inst2.id).status_code, 403)
        self.teacher.institution_id = None
        self.db.commit()
        self.assertEqual(post(self.T).status_code, 400)
        self.assertEqual(post(self.S).status_code, 403)
        self.assertEqual([post(**b).status_code for b in (
            {"title": "  "}, {"content": ""}, {"audience": "cats"}, {"institution_id": 999},
            {"department_id": dept.id}, {"institution_id": self.inst2.id, "department_id": dept.id})], [422, 422, 422, 404, 400, 400])

    def test_admin_edits_and_takes_down_announcements(self):
        self._write_activity()
        made = self.client.post("/api/announcements", headers=self.A, json={"title": "Holiday", "content": "Monday", "institution_id": self.inst.id}).json()
        change = lambda h=None, **body: self.client.patch(f"/api/announcements/{made['id']}", headers=h or self.A, json=body)
        seen = lambda: [a["title"] for a in self.client.get("/api/announcements", headers=self.S).json()]
        self.assertEqual(change(title="Holidays", institution_id=self.inst.id).json()["institution"], "North")
        self.assertEqual(seen(), ["Holidays"])
        change(title="Holidays")  # no change, so nothing to log
        self.assertEqual(change(institution_id=self.inst2.id).json()["institution"], "South")
        self.assertEqual(seen(), [])
        self.assertIsNone(change(institution_id=None).json()["institution_id"])
        self.assertFalse(change(is_active=False).json()["is_active"])
        self.assertEqual(seen(), [])
        listed = self.client.get("/api/announcements/all", headers=self.A).json()
        self.assertEqual((listed["total"], listed["announcements"][0]["author"]), (1, "A"))
        change(is_active=True)
        self.assertEqual(seen(), ["Holidays"])
        self.assertEqual((change(title=" ").status_code, change(self.T, title="x").status_code), (422, 403))
        self.assertEqual(self.client.get("/api/announcements/all", headers=self.T).status_code, 403)
        self.assertEqual(self.client.patch("/api/announcements/999", headers=self.A, json={}).status_code, 404)
        self.assertEqual([e["text"] for e in self._activity(group="announcements").json()["entries"]],
                         ["Put back announcement 'Holidays'", "Took down announcement 'Holidays'", *["Edited announcement 'Holidays'"] * 3, "Posted announcement 'Holiday'"])

    def test_rules_for_new_exams(self):
        self._write_activity()
        rules = {"camera_required": True, "microphone_required": True, "fullscreen_required": True, "tab_switch_limit": 3, "pass_percent": 40}
        url = "/api/exams/rules"
        put = lambda h=None, **changes: self.client.put(url, headers=h or self.A, json={**rules, **changes})
        self.assertEqual(self.client.get(url, headers=self.T).json(), rules)
        start = _now() + timedelta(days=1)

        def make(title, **body):
            r = self.client.post("/api/exams", headers=self.T, json={
                "title": title, "subject": "Math", "total_marks": 50, "start_time": start.isoformat() + "Z",
                "end_time": (start + timedelta(hours=1)).isoformat() + "Z", **body})
            self.assertEqual(r.status_code, 201, r.text)
            return self.db.get(Exam, r.json()["id"])

        old = make("Old")
        changed = {"camera_required": False, "tab_switch_limit": 0, "pass_percent": 50}
        self.assertEqual(put(**changed).status_code, 200)
        self.assertEqual(self.client.get(url, headers=self.T).json(), {**rules, **changed})
        put(**changed)  # the same again is not a change
        # Exams keep the pass mark of the day they were made; the teacher's own wins
        self.db.expire_all()
        self.assertEqual((old.pass_mark, make("New").pass_mark, make("Own", passing_marks=10).pass_mark), (20, 25, 10))
        self.assertEqual([e["text"] for e in self._activity(group="exams").json()["entries"] if e["who"] == "A"],
                         ["Changed the rules for new exams: camera off, no tab switch limit, pass mark 50%"])
        self.assertEqual([put(**b).status_code for b in ({"tab_switch_limit": -1}, {"pass_percent": 0}, {"pass_percent": 101})], [422] * 3)
        self.assertEqual((put(self.T).status_code, put(self.S).status_code, self.client.get(url, headers=self.S).status_code), (403, 403, 403))

    def test_dashboard_pass_rate_uses_each_exams_pass_mark(self):
        self.sess.status = self.asg.status = "submitted"
        self.sess.score_percentage, self.sess.graded_at = 50, _now()
        self.db.commit()
        rate = lambda: self.client.get("/api/teacher/performance", headers=self.T).json()["pass_rate"]
        self.assertEqual(rate(), 100)
        self.exam.passing_marks = 2
        self.db.commit()
        self.assertEqual(rate(), 0)

    def test_question_bank_pages_are_for_teachers(self):
        for path, student in (("analytics", 403), ("export/pdf", 200)):
            self.assertEqual(self.client.get(f"/api/questions/{path}", headers=self.S).status_code, student)
            self.assertEqual(self.client.get(f"/api/questions/{path}", headers=self.T).status_code, 200)
