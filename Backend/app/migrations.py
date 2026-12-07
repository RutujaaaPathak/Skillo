"""Brings a database made by an older version up to date at startup.

A new table needs nothing here: create_all makes it. A new column on a table
that people already have goes in COLUMNS. The SQL must work on both SQLite and
PostgreSQL, so write TIMESTAMP (not DATETIME) and TRUE or FALSE (not 1 or 0)."""
import re

from sqlalchemy import Engine, inspect, text

from app.services.upload_service import PHOTO

COLUMNS = {
    "users": {
        "is_verified": "BOOLEAN DEFAULT FALSE",
        "username": "VARCHAR(255)",
        "last_login": "TIMESTAMP",
        "oauth_provider": "VARCHAR(20)",
        "oauth_id": "VARCHAR(255)",
        "institution_id": "INTEGER",
        "department_id": "INTEGER",
        "roll_number": "VARCHAR(50)",
        "profile_photo_url": "VARCHAR(500)",
        "subjects": "TEXT",
        "designation": "VARCHAR(255)",
        "institution_address": "VARCHAR(500)",
        "qualifications": "TEXT",
        "experience": "TEXT",
        "bio": "TEXT",
        "specialization": "VARCHAR(255)",
        "languages": "VARCHAR(500)",
        "alternate_contact": "VARCHAR(20)",
        "updated_at": "TIMESTAMP",
        "notification_preferences": "TEXT",
        # Accounts from before teacher approval existed stay approved
        "is_approved": "BOOLEAN NOT NULL DEFAULT TRUE",
    },
    "refresh_tokens": {"ip_address": "VARCHAR(45)", "user_agent": "TEXT"},
    "exams": {
        "exam_type": "VARCHAR(50) DEFAULT 'exam'",
        "difficulty_level": "VARCHAR(20) DEFAULT 'medium'",
        "passing_marks": "INTEGER",
        "updated_at": "TIMESTAMP",
        "timezone": "VARCHAR(50) DEFAULT 'UTC'",
        "cancellation_reason": "TEXT",
        "original_start_time": "TIMESTAMP",
        "reschedule_reason": "TEXT",
        "grace_period_minutes": "INTEGER DEFAULT 0",
        "allow_late_entry": "BOOLEAN DEFAULT TRUE",
        "late_entry_cutoff_minutes": "INTEGER DEFAULT 0",
        "fullscreen_required": "BOOLEAN DEFAULT TRUE",
        "microphone_required": "BOOLEAN DEFAULT TRUE",
        "ai_monitoring_level": "VARCHAR(20) DEFAULT 'medium'",
        "face_detection_enabled": "BOOLEAN DEFAULT TRUE",
        "multiple_person_detection_enabled": "BOOLEAN DEFAULT TRUE",
        "phone_detection_enabled": "BOOLEAN DEFAULT TRUE",
        "voice_monitoring_enabled": "BOOLEAN DEFAULT TRUE",
        "screen_monitoring_enabled": "BOOLEAN DEFAULT TRUE",
        "registered_device_only": "BOOLEAN DEFAULT FALSE",
        "randomize_questions": "BOOLEAN DEFAULT TRUE",
        "shuffle_options": "BOOLEAN DEFAULT TRUE",
        "negative_marking_enabled": "BOOLEAN DEFAULT FALSE",
        "negative_marks_per_question": "FLOAT DEFAULT 0.0",
        # When students see results (right away, or once the teacher publishes)
        "results_release": "VARCHAR(20) NOT NULL DEFAULT 'immediate'",
        "results_published_at": "TIMESTAMP",
        "answer_review": "VARCHAR(20) NOT NULL DEFAULT 'none'",
        # Live room: extra time, ending early
        "extra_minutes": "INTEGER NOT NULL DEFAULT 0",
        "ended_at": "TIMESTAMP",
        "pass_percent": "INTEGER NOT NULL DEFAULT 40",
    },
    # Topics the teacher has taught
    "syllabus": {"completed": "BOOLEAN NOT NULL DEFAULT FALSE"},
    "exam_assignments": {"extra_minutes": "INTEGER NOT NULL DEFAULT 0"},
    "exam_sessions": {
        "score_percentage": "FLOAT",
        "earned_marks": "FLOAT",
        "total_marks": "FLOAT",
        "correct_count": "INTEGER",
        "pending_review_count": "INTEGER",
        "graded_at": "TIMESTAMP",
    },
    # Teacher marking of written answers
    "student_answers": {
        "teacher_marks": "FLOAT",
        "teacher_comment": "TEXT",
        "marked_by": "INTEGER REFERENCES users(id)",
        "marked_at": "TIMESTAMP",
    },
    "questions": {
        "is_deleted": "BOOLEAN DEFAULT FALSE",
        "deleted_at": "TIMESTAMP",
        "is_ai_generated": "BOOLEAN DEFAULT FALSE",
        "blooms_level": "VARCHAR(20)",
        "ai_model": "VARCHAR(100)",
        "ai_prompt_used": "VARCHAR(50)",
        "generation_source": "VARCHAR(20)",
        "practice_shared": "BOOLEAN NOT NULL DEFAULT FALSE",
    },
    "notifications": {
        "category": "VARCHAR(50) DEFAULT 'exam'",
        "is_read": "BOOLEAN DEFAULT FALSE",
        "kind": "VARCHAR(30)",
        "exam_id": "INTEGER",
        "event_at": "TIMESTAMP",
    },
    # False alarms
    "proctor_events": {"dismissed_at": "TIMESTAMP", "dismissed_by": "INTEGER REFERENCES users(id)"},
    # Who an announcement is for
    "announcements": {
        "audience": "VARCHAR(20) NOT NULL DEFAULT 'everyone'",
        "institution_id": "INTEGER REFERENCES institutions(id)",
        "department_id": "INTEGER REFERENCES departments(id)",
    },
    # Questions students ask during the exam
    "exam_messages": {
        "from_student": "BOOLEAN NOT NULL DEFAULT FALSE",
        "question_id": "INTEGER REFERENCES questions(id) ON DELETE SET NULL",
        "reply_to_id": "INTEGER REFERENCES exam_messages(id) ON DELETE SET NULL",
        "handled_at": "TIMESTAMP",
    },
}

AFTER = [
    "CREATE INDEX IF NOT EXISTS ix_notifications_exam_id ON notifications (exam_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_notification_exam_kind ON notifications (user_id, exam_id, kind)",
    "CREATE INDEX IF NOT EXISTS ix_exam_sessions_graded_at ON exam_sessions (graded_at)",
    # One row per achievement per student. Two dashboard loads at once used to
    # unlock the same achievement twice (and notify twice).
    "DELETE FROM unlocked_achievements WHERE id NOT IN ("
    "SELECT MIN(id) FROM unlocked_achievements GROUP BY user_id, achievement_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_unlocked_achievement ON unlocked_achievements (user_id, achievement_id)",
]


def run(engine: Engine) -> None:
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, columns in COLUMNS.items():
            have = {c["name"] for c in inspector.get_columns(table)}
            for name, definition in columns.items():
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))
        for statement in AFTER:
            conn.execute(text(statement))
        # Photos used to be saved with the site's address, and broke when it changed.
        for user_id, url in conn.execute(text(
                "SELECT id, profile_photo_url FROM users WHERE profile_photo_url LIKE 'http%/uploads/profile/%'")).all():
            if found := re.fullmatch(rf"https?://[^/]+({PHOTO})", url):
                conn.execute(text("UPDATE users SET profile_photo_url = :path WHERE id = :id"), {"path": found[1], "id": user_id})
