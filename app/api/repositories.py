from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.models.repository import Repository
from app.schemas.repository import RepositoryCreate, RepositoryRead

router = APIRouter(
    prefix="/repositories",
    tags=["repositories"],
)
@router.post(
    "",
    response_model=RepositoryRead,
    status_code=status.HTTP_201_CREATED,
)
def create_repository(
    repository_data: RepositoryCreate,
    db: Annotated[Session, Depends(get_db)],
) -> Repository:
    """Register a GitHub repository."""

    github_url = repository_data.github_url

    existing_repository = db.scalar(
        select(Repository).where(
            Repository.github_url == github_url
        )
    )

    if existing_repository:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Repository is already registered.",
        )

    parts = github_url.rstrip("/").split("/")
    owner = parts[-2]
    repo_name = parts[-1]

    repository = Repository(
        owner=owner,
        repo_name=repo_name,
        github_url=github_url,
    )

    db.add(repository)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        # This also handles concurrent requests attempting
        # to register the same repository.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Repository is already registered.",
        ) from exc

    db.refresh(repository)

    return repository


@router.get(
    "",
    response_model=list[RepositoryRead],
)
def list_repositories(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Repository]:
    """Return registered repositories with pagination."""

    statement = (
        select(Repository)
        .order_by(Repository.id.desc())
        .offset(offset)
        .limit(limit)
    )

    repositories = db.scalars(statement).all()

    return list(repositories)