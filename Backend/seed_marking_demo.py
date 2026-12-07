"""Add (or remove) a small demo for the marking screen in the local database.

Usage (from the Backend folder):
    python seed_marking_demo.py           # add the demo
    python seed_marking_demo.py --remove  # remove everything it added

Needs the test teacher and student from seed_test_users.py. Adds one exam,
"Marking demo (test)", with two written questions, and three submitted
papers: the test student's and two demo students' (no password, they cannot
log in). Everything it adds is marked with the @skillo.test address or the
exam title, so --remove takes out only that.
"""
import json
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.database import SessionLocal
from app.models.exam import Exam, ExamAssignment, ExamQuestion, ExamSession, StudentAnswer
from app.models.question import Question
from app.models.user import User

TITLE = "Marking demo (test)"
DEMO_STUDENTS = [("Demo Student A", "demo.a@skillo.test", "demoa"), ("Demo Student B", "demo.b@skillo.test", "demob")]
QUESTIONS = [
    ("What is photosynthesis?", "Plants use sunlight water and carbon dioxide to make glucose and oxygen", 4,
     "Full marks need sunlight, water, carbon dioxide and both products."),
    ("Why do leaves look green?", "Chlorophyll reflects green light", 2, "Must name chlorophyll."),
]
ANSWERS = [
    ["Plants make food from sunlight, water and carbon dioxide, giving out oxygen.", "Because of chlorophyll which reflects green light"],
    ["It is how plants breathe at night.", "They are painted green"],
    ["Plants use sunlight to make glucose", ""],
]


def remove(db):
    exams = db.query(Exam).filter(Exam.title == TITLE).all()
    q_ids = {eq.question_id for e in exams for eq in db.query(ExamQuestion).filter(ExamQuestion.exam_id == e.id)}
    for e in exams:
        db.delete(e)  # cascades to questions-in-exam, assignments, sessions, answers
    db.flush()
    for q in db.query(Question).filter(Question.id.in_(q_ids or [0])).all():
        db.delete(q)
    for u in db.query(User).filter(User.email.in_([e for _, e, _ in DEMO_STUDENTS])).all():
        db.delete(u)
    db.commit()


def add(db):
    teacher = db.query(User).filter(User.email == "teacher.test@skillo.test").first()
    student = db.query(User).filter(User.email == "student.test@skillo.test").first()
    if not teacher or not student:
        sys.exit("Run seed_test_users.py first.")
    remove(db)
    students = [student]
    for name, email, username in DEMO_STUDENTS:
        u = User(name=name, email=email, username=username, role="student", hashed_password="!",
                 is_active=True, is_verified=True, institution_id=student.institution_id,
                 department_id=student.department_id)
        db.add(u)
        students.append(u)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    exam = Exam(teacher_id=teacher.id, title=TITLE, subject="Biology", duration_minutes=30, total_marks=6,
                start_time=now - timedelta(hours=2), end_time=now - timedelta(hours=1), status="completed",
                camera_required=False, microphone_required=False, fullscreen_required=False,
                randomize_questions=False, shuffle_options=False)
    db.add(exam)
    db.commit()
    questions = []
    for i, (text, model, marks, notes) in enumerate(QUESTIONS):
        q = Question(teacher_id=teacher.id, subject="Biology", topic="Plants", difficulty="easy",
                     question_type="short_answer", question_text=text, correct_answer=model,
                     explanation=notes, marks=marks, options=json.dumps([]))
        db.add(q)
        db.commit()
        db.add(ExamQuestion(exam_id=exam.id, question_id=q.id, marks=marks, order_index=i))
        questions.append(q)
    for s, texts in zip(students, ANSWERS):
        asg = ExamAssignment(exam_id=exam.id, student_id=s.id, assigned_by=teacher.id, status="submitted",
                             submitted_at=now - timedelta(hours=1))
        db.add(asg)
        db.commit()
        sess = ExamSession(exam_id=exam.id, student_id=s.id, assignment_id=asg.id, status="submitted",
                           session_token=secrets.token_urlsafe(24), submitted_at=now - timedelta(hours=1))
        db.add(sess)
        db.commit()
        for q, t in zip(questions, texts):
            db.add(StudentAnswer(exam_session_id=sess.id, exam_id=exam.id, student_id=s.id, question_id=q.id,
                                 answer_text=t, answer_type="text", sync_status="synced", word_count=len(t.split())))
    db.commit()
    print(f"Added '{TITLE}' with {len(students)} submitted papers.")


if __name__ == "__main__":
    session = SessionLocal()
    try:
        if "--remove" in sys.argv:
            remove(session)
            print(f"Removed '{TITLE}' and the demo students.")
        else:
            add(session)
    finally:
        session.close()
