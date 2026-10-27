from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.security import get_current_user
from app.db.session import get_db
from app.models.interview import InterviewSession
from app.models.user import User
from app.schemas.interview_history import (
    InterviewHistoryItem,
    InterviewHistoryResponse,
)


router = APIRouter(
    prefix="/interviews",
    tags=["interviews"],
)


def get_owned_session_or_404(
    db: Session,
    session_id: int,
    user_id: int,
) -> InterviewSession:
    """
    Return the session only if it belongs to the authenticated user.

    Return the same 404 response for nonexistent and foreign sessions
    so the API does not reveal another user's session IDs.
    """
    session = db.scalar(
        select(InterviewSession).where(
            InterviewSession.id == session_id,
            InterviewSession.user_id == user_id,
        )
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interview session not found.",
        )

    return session


@router.get(
    "",
    response_model=InterviewHistoryResponse,
)
def list_interviews(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    status_filter: Literal["in_progress", "completed"] | None = Query(
        default=None,
        alias="status",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    List the authenticated user's interview sessions.

    Optional filters:
    - page: page number, starting from 1
    - page_size: records per page, between 1 and 100
    - status: in_progress or completed
    """

    filters = [
        InterviewSession.user_id == current_user.id,
    ]

    if status_filter is not None:
        filters.append(
            InterviewSession.status == status_filter
        )

    # Count all records matching the same ownership and status filters.
    total = db.scalar(
        select(func.count(InterviewSession.id)).where(*filters)
    ) or 0

    # Fetch just the requested page.
    offset = (page - 1) * page_size

    sessions = db.scalars(
        select(InterviewSession)
        .options(selectinload(InterviewSession.turns))
        .where(*filters)
        .order_by(
            InterviewSession.created_at.desc(),
            InterviewSession.id.desc(),
        )
        .offset(offset)
        .limit(page_size)
    ).all()

    items = []

    for session in sessions:
        questions_answered = sum(
            1
            for turn in session.turns
            if turn.answer is not None
        )

        items.append(
            InterviewHistoryItem(
                session_id=session.id,
                repository_url=session.repository_url,
                owner=session.owner,
                repo_name=session.repo_name,
                commit_sha=session.commit_sha,
                difficulty=session.difficulty,
                focus=session.focus,
                status=session.status,
                max_questions=session.max_questions,
                questions_answered=questions_answered,
                report_available=session.report is not None,
                created_at=session.created_at,
                updated_at=session.updated_at,
            )
        )

    total_pages = (
        (total + page_size - 1) // page_size
        if total > 0
        else 0
    )

    return InterviewHistoryResponse(
        items=items,
        page=page,
        page_size=page_size,
        total=total,
        total_pages=total_pages,
    )


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
def delete_interview(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """
    Delete an interview session owned by the authenticated user.
    """

    session = get_owned_session_or_404(
        db=db,
        session_id=session_id,
        user_id=current_user.id,
    )

    db.delete(session)
    db.commit()

    return Response(
        status_code=status.HTTP_204_NO_CONTENT
    )