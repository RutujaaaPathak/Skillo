"""Classes: joining by code, giving an exam to a whole class, and who may see
what. Also the syllabus topics a teacher has taught."""
from datetime import timedelta

from app.core.security import create_access_token
from app.models.class_group import ClassMember, ExamClass
from app.models.exam import Exam, ExamAssignment
from app.models.notification import Notification
from app.models.syllabus import Syllabus
from app.models.user import User
from test_exam_logic import ExamLogicBase, _now


def _auth(user):
    return {"Authorization": "Bearer " + create_access_token({"sub": str(user.id), "role": user.role})}


class TestClasses(ExamLogicBase):
    def setUp(self):
        super().setUp()
        self.new = User(name="New", email="n@x.test", hashed_password="x", role="student", is_active=True, is_verified=True)
        self.teacher2 = User(name="T2", email="t2@x.test", hashed_password="x", role="teacher", is_active=True, is_verified=True)
        self.db.add_all([self.new, self.teacher2])
        self.db.commit()
        self.N, self.T2 = _auth(self.new), _auth(self.teacher2)
        r = self.client.post("/api/classes", headers=self.T, json={"name": " SE A ", "subject": "Math"})
        self.assertEqual(r.status_code, 201, r.text)
        self.cls = r.json()
        self.url = f"/api/classes/{self.cls['id']}"

    def later(self, title="Later", days=3):
        exam = Exam(teacher_id=self.teacher.id, title=title, subject="Math", duration_minutes=30, total_marks=2,
                    start_time=_now() + timedelta(days=days), end_time=_now() + timedelta(days=days, hours=1), status="scheduled")
        self.db.add(exam)
        self.db.commit()
        return exam

    def join(self, headers, code=None):
        return self.client.post("/api/classes/join", headers=headers, json={"code": code or self.cls["code"]})

    def assign(self, exam, future=False, headers=None):
        return self.client.post(f"{self.url}/assign-exam", headers=headers or self.T,
                                params={"exam_id": exam.id, "assign_to_future_members": future})

    def has(self, exam, student):
        self.db.expire_all()
        return self.db.query(ExamAssignment).filter_by(exam_id=exam.id, student_id=student.id).count()

    def test_join_by_code_only_once_and_only_as_a_student(self):
        self.assertEqual(self.cls["name"], "SE A")
        self.assertEqual(self.join(self.N, self.cls["code"].lower()).status_code, 201)
        self.assertEqual(self.join(self.N).status_code, 409)
        self.assertEqual(self.join(self.T2).status_code, 403)
        self.assertEqual(self.join(self.S, "ZZZZZZ").status_code, 404)
        self.assertEqual(self.client.get(self.url, headers=self.T).json()["student_count"], 1)

    def test_a_new_code_stops_the_old_one(self):
        new = self.client.post(f"{self.url}/regenerate-code", headers=self.T).json()["code"]
        self.assertEqual(self.join(self.N).status_code, 404)
        self.assertEqual(self.join(self.N, new).status_code, 201)

    def test_assigning_gives_the_class_the_exam_and_tells_them(self):
        exam = self.later()
        self.join(self.N)
        r = self.assign(exam)
        self.assertEqual((r.status_code, r.json()["assigned_count"]), (201, 1), r.text)
        self.assertEqual(self.has(exam, self.new), 1)
        self.assertEqual(self.db.query(Notification).filter_by(user_id=self.new.id, exam_id=exam.id).count(), 1)

    def test_assigning_again_catches_up_students_who_joined_later(self):
        exam = self.later()
        self.join(self.N)
        self.assign(exam)
        self.join(self.S)
        self.assertEqual(self.has(exam, self.student), 0)
        row = self.client.get(f"{self.url}/exams", headers=self.T).json()[0]
        self.assertEqual((row["class_size"], row["total_students"]), (2, 1))
        self.assertEqual(self.assign(exam).json()["assigned_count"], 1)
        self.assertEqual((self.has(exam, self.student), self.has(exam, self.new)), (1, 1))
        self.assertEqual(self.db.query(ExamClass).count(), 1)

    def test_a_clash_is_refused_by_name_and_nothing_is_saved(self):
        first, second = self.later("First"), self.later("Second")
        self.join(self.N)
        self.assign(first)
        self.join(self.S)
        r = self.assign(second)
        self.assertEqual(r.status_code, 409)
        self.assertIn("New", r.json()["detail"])
        self.assertEqual((self.has(second, self.student), self.db.query(ExamClass).filter_by(exam_id=second.id).count()), (0, 0))

    def test_later_members_get_the_exam_unless_it_clashes(self):
        first, second, other_day = self.later("First"), self.later("Second"), self.later("Other day", 5)
        for exam in (first, second, other_day):
            self.assertEqual(self.assign(exam, future=True).status_code, 201)
        r = self.join(self.N)
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(len(r.json()["clashing_exams"]), 1)
        self.assertEqual(self.has(first, self.new) + self.has(second, self.new), 1)
        self.assertEqual(self.has(other_day, self.new), 1)

    def test_coming_back_after_removal(self):
        self.join(self.N)
        self.assertEqual(self.client.delete(f"{self.url}/members/{self.new.id}", headers=self.T).status_code, 204)
        self.assertEqual(self.client.get("/api/classes/student/classes", headers=self.N).json(), [])
        self.assertEqual(self.client.get(f"/api/classes/student/{self.cls['id']}/exams", headers=self.N).status_code, 404)
        exam = self.later()
        self.assign(exam, future=True)
        self.assertEqual(self.join(self.N).status_code, 201)
        self.assertEqual(self.has(exam, self.new), 1)

    def test_counts_are_for_this_class_only(self):
        self.join(self.S)  # has an open paper; "other" has the exam but is not in the class
        self.assign(self.exam)
        row = self.client.get(f"{self.url}/exams", headers=self.T).json()[0]
        self.assertEqual((row["total_students"], row["in_progress"], row["not_started"], row["completed"]), (1, 1, 0, 0))
        mine = self.client.get(f"/api/classes/student/{self.cls['id']}/exams", headers=self.S).json()
        self.assertEqual([x["progress"] for x in mine], ["in_progress"])
        self.sync([{"question_id": self.q1.id, "answer_text": "2", "answer_type": "mcq"}], final=True)
        self.assertEqual(self.client.get(f"{self.url}/exams", headers=self.T).json()[0]["completed"], 1)

    def test_students_only_see_class_exams_they_have(self):
        self.assign(self.later())
        self.join(self.N)
        self.assertEqual(self.client.get(f"/api/classes/student/{self.cls['id']}/exams", headers=self.N).json(), [])

    def test_other_teachers_are_kept_out(self):
        exam = self.later()
        for path in ("", "/members", "/exams"):
            self.assertEqual(self.client.get(self.url + path, headers=self.T2).status_code, 403, path)
        self.assertEqual(self.assign(exam, headers=self.T2).status_code, 403)
        own = self.client.post("/api/classes", headers=self.T2, json={"name": "B", "subject": "Math"}).json()
        r = self.client.post(f"/api/classes/{own['id']}/assign-exam", headers=self.T2, params={"exam_id": exam.id})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get("/api/classes", headers=self.N).status_code, 403)

    def test_bad_details_are_refused(self):
        for body in ({"name": " "}, {"name": None}, {"status": "gone"}, {"academic_year": "x" * 21}):
            self.assertEqual(self.client.put(self.url, headers=self.T, json=body).status_code, 422, body)
        r = self.client.put(self.url, headers=self.T, json={"status": "archived"})
        self.assertEqual((r.json()["name"], r.json()["status"]), ("SE A", "archived"))
        self.assertEqual(self.join(self.N).status_code, 400)

    def test_a_draft_cannot_be_assigned(self):
        exam = self.later()
        exam.status = "draft"
        self.db.commit()
        self.assertEqual(self.assign(exam).status_code, 400)

    def test_deleting_the_account_or_the_exam_cleans_up(self):
        from app.services.auth_service import AuthService
        self.join(self.S)
        exam = self.later()
        self.assign(exam)
        AuthService.delete_account(self.db, self.db.get(User, self.student.id), "Secret#123")
        self.assertEqual(self.db.query(ClassMember).count(), 0)
        self.db.delete(self.db.get(Exam, exam.id))
        self.db.commit()
        self.assertEqual(self.db.query(ExamClass).count(), 0)

    def test_marking_a_topic_as_taught(self):
        self.db.add_all([Syllabus(teacher_id=self.teacher.id, subject="Math", topic=t) for t in ("Add", "Words")])
        self.db.commit()
        topic = self.client.get("/api/syllabus/coverage", headers=self.T).json()["topics"][0]
        self.assertFalse(topic["completed"])
        url = f"/api/syllabus/{topic['syllabus_id']}"
        self.assertEqual(self.client.put(url, headers=self.T2, json={"completed": True}).status_code, 403)
        self.assertTrue(self.client.put(url, headers=self.T, json={"completed": True}).json()["completed"])
        body = self.client.get("/api/syllabus/coverage", headers=self.T).json()
        self.assertEqual((body["summary"]["completed"], body["summary"]["topics"]), (1, 2))
