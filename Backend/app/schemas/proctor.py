import json
import re
from datetime import datetime
from pydantic import BaseModel, Field, field_validator

# Webcam snapshots arrive as small base64 data URLs. Anything else (http
# links, javascript: URLs, SVG) would be rendered in the teacher's browser,
# so it is rejected.
_IMAGE_DATA_URL = re.compile(r"^data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$")
MAX_SCREENSHOT_CHARS = 500_000
MAX_METADATA_CHARS = 4_000


def _check_screenshot(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    if len(v) > MAX_SCREENSHOT_CHARS:
        raise ValueError("screenshot is too large")
    if not _IMAGE_DATA_URL.match(v):
        raise ValueError("screenshot_url must be a base64 JPEG, PNG or WebP data URL")
    return v

VALID_EVENT_TYPES = frozenset({
    "no_face_detected",
    "multiple_faces_detected",
    "face_mismatch",
    "student_verified",
    "camera_blocked",
    "suspicious_movement",
    "phone_detected",
    "looking_away",
    "tab_switch",
    "fullscreen_exit",
    "devtools_opened",
    "copy_paste",
    "right_click",
    "multiple_faces",
    "no_face",
    "window_blur",
})


class ProctorEventCreate(BaseModel):
    session_token: str
    event_type: str
    confidence_score: float = 1.0
    screenshot_url: str | None = None
    description: str | None = Field(default=None, max_length=1000)
    metadata: dict | None = None

    @field_validator("screenshot_url")
    @classmethod
    def validate_screenshot(cls, v: str | None) -> str | None:
        # Drop an unusable image rather than reject the event: events are
        # sent in batches, and one bad screenshot must not block the rest.
        try:
            return _check_screenshot(v)
        except ValueError:
            return None

    @field_validator("metadata")
    @classmethod
    def validate_metadata(cls, v: dict | None) -> dict | None:
        if v is not None and len(json.dumps(v, default=str)) > MAX_METADATA_CHARS:
            raise ValueError("metadata is too large")
        return v

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, v: str) -> str:
        if v not in VALID_EVENT_TYPES:
            raise ValueError(
                f"Invalid event_type '{v}'. Must be one of {sorted(VALID_EVENT_TYPES)}"
            )
        return v

    @field_validator("confidence_score")
    @classmethod
    def validate_confidence_score(cls, v: float) -> float:
        if not (0.0 <= v <= 1.0):
            raise ValueError("confidence_score must be between 0.0 and 1.0 inclusive")
        return v


class ProctorEventResponse(BaseModel):
    id: int
    exam_session_id: int
    exam_id: int
    student_id: int
    student_name: str = ""
    student_email: str = ""
    event_type: str
    confidence_score: float | None = None
    screenshot_url: str | None = None
    severity: str
    description: str | None = None
    metadata: dict | None = Field(default=None, validation_alias="metadata_")
    created_at: datetime
    dismissed_at: datetime | None = None  # marked a false alarm by the teacher

    model_config = {"from_attributes": True}



class ProctorEventResponseWithRisk(BaseModel):
    event: ProctorEventResponse
    session_risk_score: float


class ProctorFrameAnalysisCreate(BaseModel):
    session_token: str
    screenshot_url: str

    @field_validator("screenshot_url")
    @classmethod
    def validate_screenshot(cls, v: str) -> str:
        checked = _check_screenshot(v)
        if checked is None:
            raise ValueError("screenshot_url is required")
        return checked


class ProctorFrameAnalysisResponse(BaseModel):
    phone_detected: bool
    looking_away: bool
    multiple_faces: bool
    no_face: bool
    camera_blocked: bool
    description: str
    session_risk_score: float
    analysed: bool = False


class ProctorRiskReportResponse(BaseModel):
    id: int
    exam_session_id: int
    exam_id: int
    student_id: int
    student_name: str
    student_email: str
    total_events: int
    low_count: int
    medium_count: int
    high_count: int
    critical_count: int
    risk_score: float
    risk_level: str
    summary: str | None = None
    updated_at: datetime


class SecurityConfigResponse(BaseModel):
    fullscreen_required: bool
    microphone_required: bool
    camera_required: bool
    voice_verification_enabled: bool
    ai_monitoring_level: str
    face_detection_enabled: bool
    multiple_person_detection_enabled: bool
    phone_detection_enabled: bool
    voice_monitoring_enabled: bool
    screen_monitoring_enabled: bool
    registered_device_only: bool
    randomize_questions: bool
    shuffle_options: bool
    negative_marking_enabled: bool
    negative_marks_per_question: float
    tab_switch_limit: int
    is_offline_enabled: bool
    grace_period_minutes: int
    allow_late_entry: bool
    late_entry_cutoff_minutes: int


class ExamSecuritySummaryResponse(BaseModel):
    exam_id: int
    title: str
    subject: str
    status: str
    security_config: SecurityConfigResponse
    proctoring_summary: dict

