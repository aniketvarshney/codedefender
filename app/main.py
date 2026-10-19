from fastapi import FastAPI, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db.session import engine

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="An evidence-grounded AI technical interview coach.",
)
@app.get("/health", tags=["health"])
def health_check() -> dict[str, str]:
    """Check whether the API process is running."""
    return {
        "status": "ok",
        "service": "codedefender-api",
    }


@app.get("/health/ready", tags=["health"])
def readiness_check() -> dict[str, str]:
    """Check whether the API can connect to PostgreSQL."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        ) from exc

    return {
        "status": "ready",
        "database": "connected",
    }