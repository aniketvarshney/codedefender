from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.interview import InterviewSession, InterviewTurn
from app.schemas.interview import (
    AnswerEvaluation,
    AnswerSubmissionRequest,
    InterviewAnswerResponse,
    InterviewEvidence,
    InterviewPreviewRequest,
    InterviewPreviewResponse,
    InterviewQuestionResponse,
    InterviewSessionStateResponse,
    InterviewStartRequest,
    InterviewStartResponse,
)
from app.services.answer_evaluator import (
    AnswerEvaluatorConfigurationError,
    AnswerEvaluatorError,
    evaluate_answer,
)
from app.services.question_generator import (
    CodeEvidence,
    LLMConfigurationError,
    LLMServiceError,
    generate_first_question,
    select_code_evidence,
)
from app.services.repository_analyzer import (
    RepositoryFetchError,
    RepositorySource,
    fetch_repository_source,
)


router = APIRouter(
    prefix="/interviews",
    tags=["interviews"],
)


def build_evidence_response(
    path: str,
    symbol: str,
    start_line: int,
    end_line: int,
    excerpt: str,
) -> InterviewEvidence:
    return InterviewEvidence(
        path=path,
        symbol=symbol,
        start_line=start_line,
        end_line=end_line,
        excerpt=excerpt,
    )


def question_from_turn(
    turn: InterviewTurn,
) -> InterviewQuestionResponse:
    return InterviewQuestionResponse(
        turn_id=turn.id,
        turn_number=turn.turn_number,
        question=turn.question,
        focus_area=turn.focus_area,
        evidence=build_evidence_response(
            path=turn.evidence_path,
            symbol=turn.evidence_symbol,
            start_line=turn.evidence_start_line,
            end_line=turn.evidence_end_line,
            excerpt=turn.evidence_excerpt,
        ),
    )


async def prepare_first_question(
    request: InterviewPreviewRequest,
) -> tuple[RepositorySource, CodeEvidence, dict[str, str]]:
    """Fetch a repository and generate its first grounded question."""

    repository = await fetch_repository_source(
        request.github_url
    )

    evidence = select_code_evidence(repository)

    generated = await generate_first_question(
        repository=repository,
        evidence=evidence,
        difficulty=request.difficulty,
        focus=request.focus,
    )

    return repository, evidence, generated


def translate_generation_error(
    exc: Exception,
) -> HTTPException:
    """Convert known service errors into HTTP errors."""

    if isinstance(exc, RepositoryFetchError):
        return HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        )

    if isinstance(exc, LLMConfigurationError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )

    if isinstance(exc, LLMServiceError):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )

    raise exc


@router.post(
    "/preview",
    response_model=InterviewPreviewResponse,
)
async def create_interview_preview(
    request: InterviewPreviewRequest,
) -> InterviewPreviewResponse:
    """Generate a question without creating a persistent session."""

    try:
        repository, evidence, generated = await prepare_first_question(
            request
        )
    except (
        RepositoryFetchError,
        LLMConfigurationError,
        LLMServiceError,
    ) as exc:
        raise translate_generation_error(exc) from exc

    return InterviewPreviewResponse(
        repository_url=repository.repo_url,
        default_branch=repository.default_branch,
        commit_sha=repository.commit_sha,
        files_analyzed=len(repository.files),
        tree_truncated=repository.tree_truncated,
        difficulty=request.difficulty,
        focus=request.focus,
        question=generated["question"],
        focus_area=generated["focus_area"],
        evidence=build_evidence_response(
            path=evidence.path,
            symbol=evidence.symbol,
            start_line=evidence.start_line,
            end_line=evidence.end_line,
            excerpt=evidence.excerpt,
        ),
    )


@router.post(
    "/start",
    response_model=InterviewStartResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_interview(
    request: InterviewStartRequest,
    db: Annotated[Session, Depends(get_db)],
) -> InterviewStartResponse:
    """Create a persistent interview session."""

    try:
        repository, evidence, generated = await prepare_first_question(
            request
        )
    except (
        RepositoryFetchError,
        LLMConfigurationError,
        LLMServiceError,
    ) as exc:
        raise translate_generation_error(exc) from exc

    interview_session = InterviewSession(
        repository_url=repository.repo_url,
        owner=repository.owner,
        repo_name=repository.repo_name,
        commit_sha=repository.commit_sha,
        difficulty=request.difficulty,
        focus=request.focus,
        max_questions=request.max_questions,
        status="in_progress",
    )

    try:
        db.add(interview_session)
        db.flush()

        first_turn = InterviewTurn(
            session_id=interview_session.id,
            turn_number=1,
            question=generated["question"],
            focus_area=generated["focus_area"],
            evidence_path=evidence.path,
            evidence_symbol=evidence.symbol,
            evidence_start_line=evidence.start_line,
            evidence_end_line=evidence.end_line,
            evidence_excerpt=evidence.excerpt,
        )

        db.add(first_turn)
        db.commit()

        db.refresh(interview_session)
        db.refresh(first_turn)

    except SQLAlchemyError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save the interview session.",
        ) from exc

    return InterviewStartResponse(
        session_id=interview_session.id,
        repository_url=interview_session.repository_url,
        commit_sha=interview_session.commit_sha,
        difficulty=interview_session.difficulty,
        focus=interview_session.focus,
        status=interview_session.status,
        max_questions=interview_session.max_questions,
        current_question=question_from_turn(first_turn),
    )


@router.post(
    "/{session_id}/answers",
    response_model=InterviewAnswerResponse,
)
async def submit_answer(
    session_id: int,
    request: AnswerSubmissionRequest,
    db: Annotated[Session, Depends(get_db)],
) -> InterviewAnswerResponse:
    """Evaluate an answer and generate an adaptive follow-up."""

    # 1. Retrieve the interview session.
    interview_session = db.scalar(
        select(InterviewSession).where(
            InterviewSession.id == session_id
        )
    )

    if interview_session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interview session not found.",
        )

    if interview_session.status != "in_progress":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This interview has already been completed.",
        )

    # 2. Find the current unanswered question.
    current_turn = db.scalar(
        select(InterviewTurn)
        .where(
            InterviewTurn.session_id == session_id,
            InterviewTurn.answer.is_(None),
        )
        .order_by(InterviewTurn.turn_number.desc())
        .limit(1)
    )

    if current_turn is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="There is no unanswered question in this session.",
        )

    # 3. Determine whether another question is permitted.
    generate_follow_up = (
        current_turn.turn_number < interview_session.max_questions
    )

    # 4. Retrieve the previous three answered turns.
    previous_turns = list(
        db.scalars(
            select(InterviewTurn)
            .where(
                InterviewTurn.session_id == session_id,
                InterviewTurn.answer.is_not(None),
                InterviewTurn.turn_number < current_turn.turn_number,
            )
            .order_by(InterviewTurn.turn_number.desc())
            .limit(3)
        ).all()
    )

    # The query returns newest first. Send history chronologically.
    history = [
        {
            "turn_number": turn.turn_number,
            "question": turn.question,
            "answer": turn.answer or "",
            "score": turn.score,
            "rubric": turn.rubric or {},
            "gaps": turn.gaps or [],
        }
        for turn in reversed(previous_turns)
    ]

    # 5. Evaluate the answer using code evidence and interview history.
    try:
        evaluation: AnswerEvaluation = await evaluate_answer(
            question=current_turn.question,
            answer=request.answer,
            evidence_path=current_turn.evidence_path,
            evidence_excerpt=current_turn.evidence_excerpt,
            difficulty=interview_session.difficulty,
            focus=interview_session.focus,
            generate_follow_up=generate_follow_up,
            history=history,
        )

    except AnswerEvaluatorConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    except AnswerEvaluatorError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    # 6. Calculate the overall score from the rubric.
    rubric_data = evaluation.rubric.model_dump()
    rubric_values = list(rubric_data.values())

    overall_score = int(
        sum(rubric_values) / len(rubric_values) + 0.5
    )

    # 7. Save the candidate's answer and evaluation.
    current_turn.answer = request.answer
    current_turn.score = overall_score
    current_turn.rubric = rubric_data
    current_turn.strengths = evaluation.strengths
    current_turn.gaps = evaluation.gaps
    current_turn.feedback = evaluation.feedback
    current_turn.answered_at = datetime.now(timezone.utc)

    next_turn = None

    # 8. Create a follow-up if the interview has questions remaining.
    if (
        generate_follow_up
        and evaluation.next_question
        and evaluation.next_focus_area
    ):
        next_turn = InterviewTurn(
            session_id=interview_session.id,
            turn_number=current_turn.turn_number + 1,
            question=evaluation.next_question,
            focus_area=evaluation.next_focus_area,
            evidence_path=current_turn.evidence_path,
            evidence_symbol=current_turn.evidence_symbol,
            evidence_start_line=current_turn.evidence_start_line,
            evidence_end_line=current_turn.evidence_end_line,
            evidence_excerpt=current_turn.evidence_excerpt,
        )

        db.add(next_turn)

    else:
        interview_session.status = "completed"

    interview_session.updated_at = datetime.now(timezone.utc)

    # 9. Persist everything in one database transaction.
    try:
        db.commit()
        db.refresh(current_turn)

        if next_turn is not None:
            db.refresh(next_turn)

    except SQLAlchemyError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save the evaluated answer.",
        ) from exc

    return InterviewAnswerResponse(
        session_id=interview_session.id,
        evaluated_turn_number=current_turn.turn_number,
        score=overall_score,
        rubric=evaluation.rubric,
        strengths=evaluation.strengths,
        gaps=evaluation.gaps,
        feedback=evaluation.feedback,
        session_status=interview_session.status,
        questions_answered=current_turn.turn_number,
        max_questions=interview_session.max_questions,
        next_question=(
            question_from_turn(next_turn)
            if next_turn is not None
            else None
        ),
    )


@router.get(
    "/{session_id}",
    response_model=InterviewSessionStateResponse,
)
def get_interview_session(
    session_id: int,
    db: Annotated[Session, Depends(get_db)],
) -> InterviewSessionStateResponse:
    """Retrieve the session and its current unanswered question."""

    interview_session = db.scalar(
        select(InterviewSession).where(
            InterviewSession.id == session_id
        )
    )

    if interview_session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interview session not found.",
        )

    turns = list(
        db.scalars(
            select(InterviewTurn)
            .where(
                InterviewTurn.session_id == session_id
            )
            .order_by(InterviewTurn.turn_number)
        ).all()
    )

    answered_turns = [
        turn
        for turn in turns
        if turn.answer is not None
    ]

    current_turn = next(
        (
            turn
            for turn in reversed(turns)
            if turn.answer is None
        ),
        None,
    )

    return InterviewSessionStateResponse(
        session_id=interview_session.id,
        repository_url=interview_session.repository_url,
        commit_sha=interview_session.commit_sha,
        difficulty=interview_session.difficulty,
        focus=interview_session.focus,
        status=interview_session.status,
        max_questions=interview_session.max_questions,
        questions_answered=len(answered_turns),
        current_question=(
            question_from_turn(current_turn)
            if current_turn is not None
            else None
        ),
        created_at=interview_session.created_at,
        updated_at=interview_session.updated_at,
    )