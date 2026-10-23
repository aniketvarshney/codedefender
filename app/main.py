from fastapi import FastAPI, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.api.auth import router as auth_router
from app.api.interviews import router as interviews_router
from app.api.repositories import router as repositories_router
from app.core.config import settings
from app.db.session import engine


app = FastAPI(
    title=settings.app_name,
    version="0.3.0",
    description=(
        "An evidence-grounded AI technical interview coach."
    ),
)
app.include_router(auth_router, prefix="/api/v1")
app.include_router(
    repositories_router,
    prefix="/api/v1",
)

app.include_router(
    interviews_router,
    prefix="/api/v1",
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