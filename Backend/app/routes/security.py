from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_student
from app.database import get_db
from app.models.device import Device
from app.models.exam import Exam, ExamAssignment
from app.models.pre_exam_check import PreExamCheck
from app.models.user import User
from app.schemas.security import (
    FingerprintVerifyRequest,
    FingerprintVerifyResponse,
    SecurityReportRequest,
    SecurityReportResponse,
)

router = APIRouter(prefix="/security", tags=["Security"])


class HealthResponse(BaseModel):
    status: str
    timestamp: str


@router.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse(
        status="ok",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@router.post("/verify-fingerprint", response_model=FingerprintVerifyResponse)
def verify_fingerprint(
    body: FingerprintVerifyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_student),
):
    """
    Verify a device fingerprint against registered devices.

    The frontend sends a SHA-256 hash of the device fingerprint.
    This endpoint compares it against stored hashes for the user.
    Raw fingerprint data is never transmitted or stored - only the
    SHA-256 hash is persisted.
    """
    if not body.fingerprint_hash or len(body.fingerprint_hash) != 64:
        raise HTTPException(status_code=400, detail="Invalid fingerprint hash")

    device = (
        db.query(Device)
        .filter(
            Device.user_id == current_user.id,
            Device.device_fingerprint == body.fingerprint_hash,
        )
        .first()
    )

    if device:
        device.last_used_at = datetime.now(timezone.utc)
        db.commit()
        return FingerprintVerifyResponse(
            matched=True,
            message="Device verified - matches registered device",
            device_name=device.device_name,
            is_trusted=device.is_trusted,
        )

    return FingerprintVerifyResponse(
        matched=False,
        message="Device not recognized. Please register this device.",
    )


ALL_CHECKS = (
    "face_verification", "object_detection", "speech_verification",
    "hardware_check", "noise_check", "screen_integrity",
)


def required_checks(exam: Exam) -> set[str]:
    """Checks this exam needs, from the teacher's settings. Asking every
    student for camera, voice and fullscreen locked out anyone without that
    hardware even when the exam did not use it."""
    required = {"hardware_check"}
    if exam.camera_required:
        required |= {"face_verification", "object_detection"}
    if exam.voice_verification_enabled:
        required.add("speech_verification")
    if exam.microphone_required:
        required.add("noise_check")
    if exam.fullscreen_required:
        required.add("screen_integrity")
    return required


class RequirementsResponse(BaseModel):
    exam_id: int
    checks: list[str]


@router.get("/requirements/{exam_id}", response_model=RequirementsResponse)
def get_requirements(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_student),
):
    """Which pre-exam checks the student must pass for this exam."""
    assignment = db.query(ExamAssignment).filter(
        ExamAssignment.exam_id == exam_id,
        ExamAssignment.student_id == current_user.id,
    ).first()
    if not assignment:
        raise HTTPException(status_code=403, detail="You are not assigned to this exam")
    checks = required_checks(assignment.exam)
    return RequirementsResponse(exam_id=exam_id, checks=[c for c in ALL_CHECKS if c in checks])


@router.post("/report", response_model=SecurityReportResponse)
def submit_security_report(
    body: SecurityReportRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_student),
):
    """
    Record the result of the pre-exam security check for an exam.

    A passed check is required before the exam package can be downloaded
    for the first time, so the check cannot be skipped by URL.
    """
    if body.exam_id is None:
        raise HTTPException(status_code=400, detail="exam_id is required")
    assignment = db.query(ExamAssignment).filter(
        ExamAssignment.exam_id == body.exam_id,
        ExamAssignment.student_id == current_user.id,
    ).first()
    if not assignment:
        raise HTTPException(status_code=403, detail="You are not assigned to this exam")

    statuses = {r.check_name: r.status for r in body.results}
    passed = all(statuses.get(c) == "passed" for c in required_checks(assignment.exam))

    check = PreExamCheck(
        student_id=current_user.id,
        exam_id=body.exam_id,
        passed=passed,
        overall_score=body.overall_score,
        risk_level=body.risk_level[:20],
        results=[r.model_dump() for r in body.results],
        ip_address=request.client.host if request.client else None,
    )
    db.add(check)
    db.commit()
    db.refresh(check)

    return SecurityReportResponse(
        id=check.id,
        status="recorded",
        message="Security check passed" if passed else "Security check did not pass",
        passed=passed,
    )
