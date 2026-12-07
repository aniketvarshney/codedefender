from dataclasses import asdict
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.db.session import get_db
from app.models.interview import InterviewSession, InterviewTurn
from app.models.user import User

from app.schemas.interview import (
    AnswerEvaluation,
    AnswerSubmissionRequest,
    InterviewAnswerResponse,
    InterviewEvidence,
    InterviewPreviewRequest,
    InterviewPreviewResponse,
    InterviewQuestionResponse,
    InterviewReportResponse,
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
    evidence_with_related_code,
    focus_for_turn,
    CodeEvidence,
    LLMConfigurationError,
    LLMServiceError,
    generate_first_question,
    generate_question_for_evidence,
    select_code_candidates,
    select_least_used_candidate,
)

from app.services.repository_analyzer import (
    RepositoryFetchError,
    RepositorySource,
    fetch_repository_source,
)

from app.services.report_generator import (
    ReportGenerationError,
    generate_study_report,
)

from app.core.rate_limiter import rate_limit


router = APIRouter(
    prefix="/interviews",
    tags=["interviews"],
)


# ---------------------------------------------------------
# Helper functions
# ---------------------------------------------------------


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
    """Restore code evidence saved in the session's JSON pool."""

    if not isinstance(item, dict):
        return None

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


def load_repository_history(
    db: Session,
    user_id: int,
    owner: str,
    repo_name: str,
    *,
    exclude_session_id: int | None = None,
    limit: int = 100,
) -> list[InterviewTurn]:
    """
    Return recent turns for one user and repository.

    The query is newest-first for efficient limiting. The returned list
    is reversed so consumers receive chronological question history.
    """

    statement = (
        select(InterviewTurn)
        .join(
            InterviewSession,
            InterviewTurn.session_id == InterviewSession.id,
        )
        .where(
            InterviewSession.user_id == user_id,
            InterviewSession.owner == owner,
            InterviewSession.repo_name == repo_name,
        )
        .order_by(
            InterviewTurn.created_at.desc(),
            InterviewTurn.id.desc(),
        )
        .limit(limit)
    )

    if exclude_session_id is not None:
        statement = statement.where(
            InterviewSession.id != exclude_session_id
        )

    turns = list(db.scalars(statement).all())
    turns.reverse()

    return turns


def build_evidence_usage(
    turns: list[InterviewTurn],
) -> dict[tuple[str, str], int]:
    """Count how often each path and symbol appears in the supplied turns."""

    usage: dict[tuple[str, str], int] = {}

    for turn in turns:
        key = (
            turn.evidence_path.lower(),
            turn.evidence_symbol.lower(),
        )

        usage[key] = usage.get(key, 0) + 1

    return usage


def questions_from_turns(
    turns: list[InterviewTurn],
    limit: int = 25,
) -> list[str]:
    """Extract the most recent valid questions from a list of turns."""

    questions = [
        turn.question
        for turn in turns
        if isinstance(turn.question, str) and turn.question.strip()
    ]

    return questions[-limit:]


# ---------------------------------------------------------
# Prepare the first interview question
# ---------------------------------------------------------


async def prepare_first_question(
    request: InterviewPreviewRequest,
    *,
    db: Session | None = None,
    user_id: int | None = None,
) -> tuple[
    RepositorySource,
    CodeEvidence,
    dict[str, str],
    list[CodeEvidence],
]:
    """
    Fetch repository code, consider previous sessions, and generate
    the opening question.

    Authenticated starts provide db and user_id, allowing previous
    interview history to influence evidence selection.
    Public preview requests do not access saved interview history.
    """

    repository = await fetch_repository_source(
        request.github_url
    )

    # Keep a broader evidence pool so later questions can explore
    # other functions and classes.
    candidates = select_code_candidates(
        repository,
        max_candidates=30,
    )

    if not candidates:
        raise LLMServiceError(
            "No suitable code evidence was found."
        )

    historical_turns: list[InterviewTurn] = []

    if db is not None and user_id is not None:
        historical_turns = load_repository_history(
            db=db,
            user_id=user_id,
            owner=repository.owner,
            repo_name=repository.repo_name,
            limit=100,
        )

    evidence_usage = build_evidence_usage(
        historical_turns
    )

    previous_questions = questions_from_turns(
        historical_turns,
        limit=25,
    )

    # Prefer code evidence that has appeared less frequently in
    # the user's previous interviews on this repository.
    evidence = select_least_used_candidate(
        candidates=candidates,
        evidence_usage=evidence_usage,
        previous_questions=previous_questions,
    )

    question_focus = focus_for_turn(
        request.focus, 1, getattr(request, "max_questions", 5)
    )
    if question_focus in {"architecture", "code", "python"}:
        evidence = evidence_with_related_code(evidence, candidates)

    generated = await generate_first_question(
        repository=repository,
        evidence=evidence,
        difficulty=request.difficulty,
        focus=question_focus,
        previous_questions=previous_questions,
    )

    return (
        repository,
        evidence,
        generated,
        candidates,
    )


def translate_generation_error(
    exc: Exception,
) -> HTTPException:
    """Convert repository and LLM errors into HTTP responses."""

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


def get_owned_session_or_404(
    db: Session,
    session_id: int,
    user_id: int,
) -> InterviewSession:
    """Retrieve a session only if it belongs to the authenticated user."""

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


# ---------------------------------------------------------
# Preview an interview question
# ---------------------------------------------------------


@router.post(
    "/preview",
    response_model=InterviewPreviewResponse,
    dependencies=[
        Depends(
            rate_limit(
                scope="interview_preview",
                limit=10,
                window_seconds=60,
            )
        )
    ],
)
async def create_interview_preview(
    request: InterviewPreviewRequest,
) -> InterviewPreviewResponse:
    """
    Generate a question without creating a persistent session.

    This endpoint remains public because it does not create a saved
    interview or modify a user's interview history.
    """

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


# ---------------------------------------------------------
# Start an authenticated interview
# ---------------------------------------------------------


@router.post(
    "/start",
    response_model=InterviewStartResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(
            rate_limit(
                scope="interview_start",
                limit=5,
                window_seconds=60,
            )
        )
    ],
)
async def start_interview(
    request: InterviewStartRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> InterviewStartResponse:
    """Create an interview session owned by the logged-in user."""

    try:
        (
            repository,
            evidence,
            generated,
            candidates,
        ) = await prepare_first_question(
            request,
            db=db,
            user_id=current_user.id,
        )

    except (
        RepositoryFetchError,
        LLMConfigurationError,
        LLMServiceError,
    ) as exc:
        raise translate_generation_error(exc) from exc

    interview_session = InterviewSession(
        user_id=current_user.id,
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


# ---------------------------------------------------------
# Submit an answer and generate an adaptive follow-up
# ---------------------------------------------------------


@router.post(
    "/{session_id}/answers",
    response_model=InterviewAnswerResponse,
    dependencies=[
        Depends(
            rate_limit(
                scope="interview_answers",
                limit=10,
                window_seconds=60,
            )
        )
    ],
)
async def submit_answer(
    session_id: int,
    request: AnswerSubmissionRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> InterviewAnswerResponse:
    """Evaluate an answer and optionally generate the next question."""

    interview_session = get_owned_session_or_404(
        db=db,
        session_id=session_id,
        user_id=current_user.id,
    )

    if interview_session.status != "in_progress":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This interview has already been completed.",
        )

    all_turns = list(
        db.scalars(
            select(InterviewTurn)
            .where(InterviewTurn.session_id == session_id)
            .order_by(InterviewTurn.turn_number)
        ).all()
    )

    current_turn = all_turns[-1] if all_turns else None
    if current_turn is None or (current_turn.answer is None and request.answer is None):
        raise HTTPException(status_code=409, detail="An unanswered question requires an answer.")
    generate_follow_up = current_turn.turn_number < interview_session.max_questions

    # Include a limited history to support adaptive answer evaluation.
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

    if current_turn.answer is None:
        # Evaluate the candidate's current answer.
        try:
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

        rubric_data = evaluation.rubric.model_dump()
        rubric_values = list(rubric_data.values())

        overall_score = int(
            sum(rubric_values) / len(rubric_values) + 0.5
        )

        current_turn.answer = request.answer
        current_turn.score = overall_score
        current_turn.rubric = rubric_data
        current_turn.strengths = evaluation.strengths
        current_turn.gaps = evaluation.gaps
        current_turn.feedback = evaluation.feedback
        current_turn.answered_at = datetime.now(timezone.utc)

        if generate_follow_up:
            interview_session.updated_at = current_turn.answered_at
            try:
                db.commit()
            except SQLAlchemyError as exc:
                db.rollback()
                raise HTTPException(status_code=500, detail="Could not save the evaluated answer.") from exc

    else:
        if request.answer is not None and request.answer != current_turn.answer:
            raise HTTPException(status_code=409, detail="This answer is already saved. Retry the next question.")
        overall_score = current_turn.score
        evaluation = AnswerEvaluation(
            rubric=current_turn.rubric,
            strengths=current_turn.strengths or [],
            gaps=current_turn.gaps or [],
            feedback=current_turn.feedback,
        )

    next_turn = None
    next_evidence = None
    generated = None

    # -----------------------------------------------------
    # Generate the next question
    # -----------------------------------------------------

    if generate_follow_up:
        # Evidence already used within this interview.
        used_evidence = {
            (turn.evidence_path.lower(), turn.evidence_symbol.lower())
            for turn in all_turns
        }

        # Retrieve previous turns from this user's other interviews
        # on the same repository. Do not include the current session.
        historical_turns = load_repository_history(
            db=db,
            user_id=current_user.id,
            owner=interview_session.owner,
            repo_name=interview_session.repo_name,
            exclude_session_id=interview_session.id,
            limit=100,
        )

        # Include both prior interviews and this session. This matters when
        # every candidate has already been used in the current interview:
        # choose the least-used (path, symbol) across the full history.
        combined_evidence_usage = build_evidence_usage(
            historical_turns + all_turns
        )

        historical_questions = questions_from_turns(
            historical_turns,
            limit=100,
        )

        current_questions = questions_from_turns(
            all_turns,
            limit=100,
        )

        # The generator uses this history to discourage repeated questions.
        previous_questions = (
            historical_questions + current_questions
        )[-25:]

        # Restore valid candidates from the session's saved JSON pool.
        pool_candidates: list[CodeEvidence] = []

        for item in interview_session.question_pool or []:
            candidate = evidence_from_pool(item)

            if candidate is not None:
                pool_candidates.append(candidate)

        # First, prefer evidence not yet used in this session.
        unused_candidates = [
            candidate
            for candidate in pool_candidates
            if (candidate.path.lower(), candidate.symbol.lower())
            not in used_evidence
        ]

        if unused_candidates:
            next_evidence = select_least_used_candidate(
                candidates=unused_candidates,
                evidence_usage=combined_evidence_usage,
                previous_questions=previous_questions,
            )

        elif pool_candidates:
            # When all evidence has been used in the current session,
            # choose the least-used candidate from the full pool.
            next_evidence = select_least_used_candidate(
                candidates=pool_candidates,
                evidence_usage=combined_evidence_usage,
                previous_questions=previous_questions,
            )

        else:
            # Fallback for older sessions with an empty or invalid pool.
            next_evidence = CodeEvidence(
                path=current_turn.evidence_path,
                symbol=current_turn.evidence_symbol,
                start_line=current_turn.evidence_start_line,
                end_line=current_turn.evidence_end_line,
                excerpt=current_turn.evidence_excerpt,
            )

        question_focus = focus_for_turn(
            interview_session.focus,
            current_turn.turn_number + 1,
            interview_session.max_questions,
        )
        if question_focus in {"architecture", "code", "python"}:
            next_evidence = evidence_with_related_code(next_evidence, pool_candidates)

        try:
            generated = await generate_question_for_evidence(
                owner=interview_session.owner,
                repo_name=interview_session.repo_name,
                evidence=next_evidence,
                difficulty=interview_session.difficulty,
                focus=question_focus,
                previous_questions=previous_questions,
                learning_gaps=evaluation.gaps,
                turn_number=current_turn.turn_number + 1,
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

    # -----------------------------------------------------
    # Calculate and persist the answer evaluation
    # -----------------------------------------------------

    if generate_follow_up and generated and next_evidence:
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


# ---------------------------------------------------------
# Retrieve an authenticated interview session
# ---------------------------------------------------------


@router.get(
    "/{session_id}",
    response_model=InterviewSessionStateResponse,
)
def get_interview_session(
    session_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> InterviewSessionStateResponse:
    """Retrieve interview state, restricted to the session owner."""

    interview_session = get_owned_session_or_404(
        db=db,
        session_id=session_id,
        user_id=current_user.id,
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


# ---------------------------------------------------------
# Generate or retrieve a completed interview report
# ---------------------------------------------------------


@router.post(
    "/{session_id}/report",
    response_model=InterviewReportResponse,
    dependencies=[
        Depends(
            rate_limit(
                scope="interview_report",
                limit=5,
                window_seconds=60,
            )
        )
    ],
)
async def create_interview_report(
    session_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    regenerate: bool = Query(default=False),
) -> InterviewReportResponse:
    """
    Generate a study report for a completed interview.

    A cached report is reused unless regenerate=true.
    Only the user who owns the interview can retrieve the report.
    """

    interview_session = get_owned_session_or_404(
        db=db,
        session_id=session_id,
        user_id=current_user.id,
    )

    if interview_session.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complete the interview before generating its report.",
        )

    # Reuse a saved report unless regeneration was requested.
    if interview_session.report and not regenerate:
        try:
            return InterviewReportResponse.model_validate(
                interview_session.report
            )
        except Exception:
            # Older cached content may not match the current schema.
            pass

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

    if not answered_turns:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This interview has no evaluated answers.",
        )

    scores = [
        turn.score
        for turn in answered_turns
        if turn.score is not None
    ]

    overall_score = (
        round(sum(scores) / len(scores), 2)
        if scores
        else 0.0
    )

    rubric_dimensions = (
        "technical_correctness",
        "reasoning",
        "code_specificity",
        "tradeoff_awareness",
    )

    rubric_averages = {}

    for dimension in rubric_dimensions:
        values = [
            turn.rubric[dimension]
            for turn in answered_turns
            if (
                isinstance(turn.rubric, dict)
                and dimension in turn.rubric
                and isinstance(
                    turn.rubric[dimension],
                    (int, float),
                )
            )
        ]

        rubric_averages[dimension] = (
            round(sum(values) / len(values), 2)
            if values
            else 0.0
        )

    # Pass the recorded interview data to the report generator.
    turn_data = [
        {
            "turn_number": turn.turn_number,
            "question": turn.question,
            "focus_area": turn.focus_area,
            "answer": turn.answer,
            "score": turn.score,
            "rubric": turn.rubric or {},
            "strengths": turn.strengths or [],
            "gaps": turn.gaps or [],
            "feedback": turn.feedback or "",
            "evidence": {
                "path": turn.evidence_path,
                "symbol": turn.evidence_symbol,
                "start_line": turn.evidence_start_line,
                "end_line": turn.evidence_end_line,
                "excerpt": turn.evidence_excerpt,
            },
        }
        for turn in answered_turns
    ]

    try:
        content = await generate_study_report(
            turns=turn_data,
            difficulty=interview_session.difficulty,
            focus=interview_session.focus,
            overall_score=overall_score,
            rubric_averages=rubric_averages,
        )

    except ReportGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not generate the interview study report.",
        ) from exc

    generated_at = datetime.now(timezone.utc)

    report = InterviewReportResponse(
        session_id=interview_session.id,
        repository_url=interview_session.repository_url,
        commit_sha=interview_session.commit_sha,
        questions_answered=len(answered_turns),
        overall_score=overall_score,
        rubric_averages=rubric_averages,
        summary=content.summary,
        strengths=content.strengths,
        development_areas=content.development_areas,
        study_plan=content.study_plan,
        evaluation_limitations=content.evaluation_limitations,
        report_generated_at=generated_at,
    )

    # Save the report as JSON so future requests can reuse it.
    interview_session.report = report.model_dump(mode="json")
    interview_session.report_generated_at = generated_at
    interview_session.updated_at = generated_at

    try:
        db.commit()

    except SQLAlchemyError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save the interview report.",
        ) from exc

    return report