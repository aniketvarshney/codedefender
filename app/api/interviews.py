from dataclasses import asdict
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
    generate_question_for_evidence,
    select_code_candidates,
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


def evidence_key(
    path: str,
    symbol: str,
    start_line: int,
    end_line: int,
) -> tuple[str, str, int, int]:
    return (
        path,
        symbol,
        start_line,
        end_line,
    )


def evidence_key_from_turn(
    turn: InterviewTurn,
) -> tuple[str, str, int, int]:
    return evidence_key(
        turn.evidence_path,
        turn.evidence_symbol,
        turn.evidence_start_line,
        turn.evidence_end_line,
    )


def evidence_from_pool(
    item: dict,
) -> CodeEvidence | None:
    """Restore evidence saved in the session's JSON pool."""

    try:
        return CodeEvidence(
            path=item["path"],
            symbol=item["symbol"],
            start_line=item["start_line"],
            end_line=item["end_line"],
            excerpt=item["excerpt"],
        )
    except (KeyError, TypeError, ValueError):
        return None


async def prepare_first_question(
    request: InterviewPreviewRequest,
) -> tuple[
    RepositorySource,
    CodeEvidence,
    dict[str, str],
    list[CodeEvidence],
]:
    """Fetch a repository, build an evidence pool, and ask a question."""

    repository = await fetch_repository_source(
        request.github_url
    )

    candidates = select_code_candidates(repository)

    if not candidates:
        raise LLMServiceError(
            "No suitable code evidence was found."
        )

    evidence = candidates[0]

    generated = await generate_first_question(
        repository=repository,
        evidence=evidence,
        difficulty=request.difficulty,
        focus=request.focus,
    )

    return repository, evidence, generated, candidates


def translate_generation_error(
    exc: Exception,
) -> HTTPException:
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
        (
            repository,
            evidence,
            generated,
            _candidates,
        ) = await prepare_first_question(request)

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
    """Create a session with a saved pool of candidate code evidence."""

    try:
        (
            repository,
            evidence,
            generated,
            candidates,
        ) = await prepare_first_question(request)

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
        question_pool=[
            asdict(candidate)
            for candidate in candidates
        ],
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
    """Evaluate an answer and select new code evidence for a follow-up."""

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

    generate_follow_up = (
        current_turn.turn_number < interview_session.max_questions
    )

    all_turns = list(
        db.scalars(
            select(InterviewTurn)
            .where(InterviewTurn.session_id == session_id)
            .order_by(InterviewTurn.turn_number)
        ).all()
    )

    prior_answered_turns = [
        turn
        for turn in all_turns
        if (
            turn.answer is not None
            and turn.turn_number < current_turn.turn_number
        )
    ][-3:]

    history = [
        {
            "turn_number": turn.turn_number,
            "question": turn.question,
            "answer": turn.answer or "",
            "score": turn.score,
            "rubric": turn.rubric or {},
            "gaps": turn.gaps or [],
        }
        for turn in prior_answered_turns
    ]

    try:
        # Evaluation and question generation are separate:
        # the evaluator scores the answer; the question generator
        # then selects evidence and creates the next question.
        evaluation: AnswerEvaluation = await evaluate_answer(
            question=current_turn.question,
            answer=request.answer,
            evidence_path=current_turn.evidence_path,
            evidence_excerpt=current_turn.evidence_excerpt,
            difficulty=interview_session.difficulty,
            focus=interview_session.focus,
            generate_follow_up=False,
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

    next_turn = None

    if generate_follow_up:
        used_evidence = {
            evidence_key_from_turn(turn)
            for turn in all_turns
        }

        next_evidence = None

        for item in interview_session.question_pool or []:
            candidate = evidence_from_pool(item)

            if candidate is None:
                continue

            candidate_key = evidence_key(
                candidate.path,
                candidate.symbol,
                candidate.start_line,
                candidate.end_line,
            )

            if candidate_key not in used_evidence:
                next_evidence = candidate
                break

        # Small repositories may not contain enough distinct symbols.
        # In that case, use the current evidence for a deeper question.
        if next_evidence is None:
            next_evidence = CodeEvidence(
                path=current_turn.evidence_path,
                symbol=current_turn.evidence_symbol,
                start_line=current_turn.evidence_start_line,
                end_line=current_turn.evidence_end_line,
                excerpt=current_turn.evidence_excerpt,
            )

        previous_questions = [
            turn.question
            for turn in all_turns
        ]

        try:
            generated = await generate_question_for_evidence(
                owner=interview_session.owner,
                repo_name=interview_session.repo_name,
                evidence=next_evidence,
                difficulty=interview_session.difficulty,
                focus=interview_session.focus,
                previous_questions=previous_questions,
                learning_gaps=evaluation.gaps,
            )

        except LLMConfigurationError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

        except LLMServiceError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

    rubric_data = evaluation.rubric.model_dump()
    rubric_values = list(rubric_data.values())

    overall_score = int(
        sum(rubric_values) / len(rubric_values) + 0.5
    )

    # Save the current answer and evaluation.
    current_turn.answer = request.answer
    current_turn.score = overall_score
    current_turn.rubric = rubric_data
    current_turn.strengths = evaluation.strengths
    current_turn.gaps = evaluation.gaps
    current_turn.feedback = evaluation.feedback
    current_turn.answered_at = datetime.now(timezone.utc)

    if generate_follow_up and generated:
        next_turn = InterviewTurn(
            session_id=interview_session.id,
            turn_number=current_turn.turn_number + 1,
            question=generated["question"],
            focus_area=generated["focus_area"],
            evidence_path=next_evidence.path,
            evidence_symbol=next_evidence.symbol,
            evidence_start_line=next_evidence.start_line,
            evidence_end_line=next_evidence.end_line,
            evidence_excerpt=next_evidence.excerpt,
        )

        db.add(next_turn)
    else:
        interview_session.status = "completed"

    interview_session.updated_at = datetime.now(timezone.utc)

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
    """Retrieve a session and its current unanswered question."""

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
            .where(InterviewTurn.session_id == session_id)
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