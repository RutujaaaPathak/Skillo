import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_fastapi_instrumentator import Instrumentator
from sentry_sdk import init as sentry_init
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text
from sqlalchemy.exc import DataError

from app import migrations
from app.core.config import settings
from app.core.logging_config import setup_logging
from app.core.rate_limiter import limiter
from app.core.security_headers import SecurityHeadersMiddleware
from app.database import engine, Base
from app.routes.classes import router as classes_router
from app.routes.marking import router as marking_router
from app.routes.results import router as results_router
from app.routes.reports import router as reports_router
from app.routes.blueprints import router as blueprints_router
from app.routes.practice import router as practice_router, teacher_router as practice_teacher_router
from app.routes.live import router as live_router, student_router as live_student_router
from app.routes.live_media import router as live_media_router, snapshot_router as live_snapshot_router
from app.routes import (
    admin_dashboard_router,
    admin_router,
    achievements_router,
    announcement_router,
    auth_router,
    departments_router,
    devices_router,
    emergency_contacts_router,
    exams_router,
    institutions_router,
    notifications_router,
    profile_router,
    proctor_router,
    questions_router,
    security_router,
    students_router,
    syllabus_router,
    teacher_proctor_router,
    teacher_router,
    webauthn_router,
)
from app.models.achievement import UnlockedAchievement
from app.models.notification import Notification
from app.services.email_service import EmailService

setup_logging()
logger = structlog.get_logger()


if settings.SENTRY_DSN:
    sentry_init(
        dsn=settings.SENTRY_DSN,
        environment=settings.SENTRY_ENVIRONMENT,
        integrations=[
            FastApiIntegration(),
            LoggingIntegration(level=None, event_level=None),
        ],
        traces_sample_rate=0.1,
        send_default_pii=False,
    )
    logger.info("sentry_initialized", environment=settings.SENTRY_ENVIRONMENT)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    migrations.run(engine)

    if settings.SMTP_HOST and settings.SMTP_USER:
        if EmailService.verify_config():
            logger.info("smtp_verified")
        else:
            logger.warning("smtp_connection_failed")
    else:
        logger.info("smtp_not_configured")

    from app.services.scheduler import start as start_scheduler, shutdown as stop_scheduler
    start_scheduler()
    yield
    stop_scheduler()
    engine.dispose()
    logger.info("shutdown_complete")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=settings.APP_DESCRIPTION,
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    # Lets the browser read a download's file name (Excel exports).
    expose_headers=["Content-Disposition"],
)
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(SecurityHeadersMiddleware)

os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

app.include_router(auth_router, prefix="/api")
app.include_router(profile_router, prefix="/api")
app.include_router(devices_router, prefix="/api")
app.include_router(questions_router, prefix="/api")
app.include_router(exams_router, prefix="/api")
app.include_router(students_router, prefix="/api")
app.include_router(proctor_router, prefix="/api")
app.include_router(teacher_proctor_router, prefix="/api")
app.include_router(teacher_router, prefix="/api")
app.include_router(admin_router, prefix="/api")
app.include_router(admin_dashboard_router, prefix="/api")
app.include_router(announcement_router, prefix="/api")
app.include_router(emergency_contacts_router, prefix="/api")
app.include_router(institutions_router, prefix="/api")
app.include_router(departments_router, prefix="/api")
app.include_router(notifications_router, prefix="/api")
app.include_router(achievements_router, prefix="/api")
app.include_router(webauthn_router, prefix="/api")
app.include_router(syllabus_router, prefix="/api")
app.include_router(security_router, prefix="/api")
app.include_router(marking_router, prefix="/api")
app.include_router(classes_router, prefix="/api")
app.include_router(results_router, prefix="/api")
app.include_router(reports_router, prefix="/api")
app.include_router(blueprints_router, prefix="/api")
app.include_router(live_router, prefix="/api")
app.include_router(practice_router, prefix="/api")
app.include_router(practice_teacher_router, prefix="/api")
app.include_router(live_student_router, prefix="/api")
app.include_router(live_media_router, prefix="/api")
app.include_router(live_snapshot_router, prefix="/api")


if settings.ENABLE_METRICS:
    Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/ready")
def readiness():
    status = "ok"
    checks = {}

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:
        checks["database"] = str(e)
        status = "degraded"

    if settings.SMTP_HOST and settings.SMTP_USER:
        checks["smtp"] = "ok" if EmailService.verify_config() else "unreachable"
    else:
        checks["smtp"] = "skipped"

    http_code = 200 if status == "ok" else 503
    return JSONResponse(
        status_code=http_code,
        content={"status": status, "checks": checks, "timestamp": datetime.now(timezone.utc).isoformat()},
    )


# PostgreSQL refuses a value that is too long or too large. SQLite keeps it.
@app.exception_handler(DataError)
def data_error_handler(request: Request, exc: DataError):
    logger.warning("value_refused", path=request.url.path, reason=type(exc.orig).__name__)
    return JSONResponse(status_code=422, content={"detail": "Something you entered is too long or too large. Shorten it and try again."})


@app.exception_handler(Exception)
def global_exception_handler(request: Request, exc: Exception):
    if isinstance(exc, RateLimitExceeded):
        raise exc
    logger.error("unhandled_exception", path=str(request.url), exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "path": str(request.url)},
    )
