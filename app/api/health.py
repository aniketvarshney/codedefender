import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db


logger = logging.getLogger("app.health")

router = APIRouter(tags=["health"])


@router.get("/health/live")
def liveness():
    """
    Check whether the application process is responding.

    This endpoint does not depend on the database or LLM provider.
    """
    return {"status": "ok"}


@router.get("/health/ready")
def readiness(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Check whether the application can access its database.
    """

    try:
        db.execute(text("SELECT 1"))

    except SQLAlchemyError as exc:
        request_id = getattr(
            request.state,
            "request_id",
            None,
        )

        logger.error(
            "readiness_check_failed "
            "request_id=%s component=database error_type=%s",
            request_id,
            type(exc).__name__,
        )

        headers = {}
        if request_id:
            headers["X-Request-ID"] = request_id

        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "checks": {
                    "database": "unavailable",
                },
            },
            headers=headers,
        )

    return {
        "status": "ready",
        "checks": {
            "database": "ok",
        },
    }