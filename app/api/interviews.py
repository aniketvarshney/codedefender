from dataclasses import asdict
from datetime import datetime, timezone
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)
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
    CodeEvidence,
    LLMConfigurationError,
    LLMServiceError,
    generate_first_question,
    generate_question_for_evidence,
    select_code_candidates,
)
from app.services.report_generator import (
    ReportGenerationError,
    generate_study_report,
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


# ---------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------


def build_evidence_response(
    path: str,
    symbol: str,
    start_line: int,
    end_line: int,
    excerpt: str,
) -> InterviewEvidence:
    """Convert stored code evidence into an API response."""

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
    """Convert a saved interview turn into a question response."""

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
    """Create a stable key for identifying code evidence."""

    return (
        path,
        symbol,
        start_line,
        end_line,
    )


def evidence_key_from_turn(
    turn: InterviewTurn,
) -> tuple[str, str, int, int]:
    """Get the evidence key associated with a saved turn."""

    return evidence_key(
        turn.evidence_path,
        turn.evidence_symbol,
        turn.evidence_start_line,
        turn.evidence_end_line,
    )


def evidence_from_pool(
    item: dict,
) -> CodeEvidence | None:
    """Restore a code-evidence object from the stored JSON pool."""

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


def translate_generation_error(
    exc: Exception,
) -> HTTPException:
    """Translate known repository and LLM errors to HTTP responses."""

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


async def prepare_first_question(
    request: InterviewPreviewRequest,
) -> tuple[
    RepositorySource,
    CodeEvidence,
    dict[str, str],
    list[CodeEvidence],
]:
    """Fetch a repository, build its evidence pool, and generate a question."""

    repository = await fetch_repository_source(
        request.github_url
    )

    candidates = select_code_candidates(repository)

    if not candidates:
        raise LLMServiceError(
            "No suitable code evidence was found in the repository."
        )

    # Use the first candidate for the initial question.
    evidence = candidates[0]

    generated = await generate_first_question(
        repository=repository,
        evidence=evidence,
        difficulty=request.difficulty,
        focus=request.focus,
    )

    return repository, evidence, generated, candidates


# ---------------------------------------------------------
# 1. Preview a question without saving an interview
# ---------------------------------------------------------


@router.post(
    "/preview",
    response_model=InterviewPreviewResponse,
)
async def create_interview_preview(
    request: InterviewPreviewRequest,
) -> InterviewPreviewResponse:
    """Generate a repository-specific question without persistence."""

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
# 2. Start and persist an interview session
# ---------------------------------------------------------


@router.post(
    "/start",
    response_model=InterviewStartResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_interview(
    request: InterviewStartRequest,
    db: Annotated[Session, Depends(get_db)],
) -> InterviewStartResponse:
    """Create an interview session and save the initial question."""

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


# ---------------------------------------------------------
# 3. Submit an answer, evaluate it, and generate a follow-up
# ---------------------------------------------------------


@router.post(
    "/{session_id}/answers",
    response_model=InterviewAnswerResponse,
)
async def submit_answer(
    session_id: int,
    request: AnswerSubmissionRequest,
    db: Annotated[Session, Depends(get_db)],
) -> InterviewAnswerResponse:
    """Evaluate a candidate answer and advance the interview."""

    # Step 1: Load the session.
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

    # Step 2: Find the current unanswered question.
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

    # Step 3: Load previous interview turns for agent memory.
    all_turns = list(
        db.scalars(
            select(InterviewTurn)
            .where(
                InterviewTurn.session_id == session_id
            )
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

    # Step 4: Evaluate the candidate's answer.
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

    # Step 5: Select code evidence for the next question.
    next_turn = None
    generated = None
    next_evidence = None

    if generate_follow_up:
        used_evidence = {
            evidence_key_from_turn(turn)
            for turn in all_turns
        }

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

        # A small repository may have no unused candidates.
        # In that case, reuse the current evidence for a deeper question.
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

    # Step 6: Calculate the overall score from the rubric.
    rubric_data = evaluation.rubric.model_dump()
    rubric_values = list(rubric_data.values())

    overall_score = int(
        sum(rubric_values) / len(rubric_values) + 0.5
    )

    # Step 7: Save the answer and its evaluation.
    current_turn.answer = request.answer
    current_turn.score = overall_score
    current_turn.rubric = rubric_data
    current_turn.strengths = evaluation.strengths
    current_turn.gaps = evaluation.gaps
    current_turn.feedback = evaluation.feedback
    current_turn.answered_at = datetime.now(timezone.utc)

    if (
        generate_follow_up
        and generated is not None
        and next_evidence is not None
    ):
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

    # Step 8: Commit the answer and next question atomically.
    try:
        db.commit()
        db.refresh(current_turn)

        if next_turn is not None:
            db.refresh(next_turn)

        db.refresh(interview_session)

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
# 4. Retrieve a saved interview session
# ---------------------------------------------------------


@router.get(
    "/{session_id}",
    response_model=InterviewSessionStateResponse,
)
def get_interview_session(
    session_id: int,
    db: Annotated[Session, Depends(get_db)],
) -> InterviewSessionStateResponse:
    """Retrieve interview progress and the current unanswered question."""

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


# ---------------------------------------------------------
# 5. Generate and cache the final study report
# ---------------------------------------------------------


@router.post(
    "/{session_id}/report",
    response_model=InterviewReportResponse,
)
async def create_interview_report(
    session_id: int,
    db: Annotated[Session, Depends(get_db)],
    regenerate: bool = Query(default=False),
) -> InterviewReportResponse:
    """
    Generate a study report for a completed interview.

    A saved report is reused unless regenerate=true is supplied.
    """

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

    if interview_session.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Complete the interview before generating "
                "the final report."
            ),
        )

    # Return the cached report without calling the LLM again.
    if interview_session.report and not regenerate:
        return InterviewReportResponse.model_validate(
            interview_session.report
        )

    turns = list(
        db.scalars(
            select(InterviewTurn)
            .where(
                InterviewTurn.session_id == session_id,
                InterviewTurn.answer.is_not(None),
            )
            .order_by(InterviewTurn.turn_number)
        ).all()
    )

    scored_turns = [
        turn
        for turn in turns
        if turn.score is not None
    ]

    if not scored_turns:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This interview has no evaluated answers.",
        )

    dimensions = (
        "technical_correctness",
        "reasoning",
        "code_specificity",
        "tradeoff_awareness",
    )

    # Calculate the average score from saved answers.
    overall_score = round(
        sum(turn.score for turn in scored_turns)
        / len(scored_turns),
        2,
    )

    # Calculate each rubric average independently.
    rubric_averages = {}

    for dimension in dimensions:
        scores = [
            turn.rubric[dimension]
            for turn in scored_turns
            if (
                turn.rubric is not None
                and dimension in turn.rubric
                and isinstance(
                    turn.rubric[dimension],
                    (int, float),
                )
                and not isinstance(
                    turn.rubric[dimension],
                    bool,
                )
            )
        ]

        rubric_averages[dimension] = (
            round(sum(scores) / len(scores), 2)
            if scores
            else 0.0
        )

    turn_payload = [
        {
            "turn_number": turn.turn_number,
            "question": turn.question,
            "answer": turn.answer or "",
            "score": turn.score,
            "rubric": turn.rubric or {},
            "strengths": turn.strengths or [],
            "gaps": turn.gaps or [],
            "feedback": turn.feedback or "",
            "evidence_path": turn.evidence_path,
            "evidence_symbol": turn.evidence_symbol,
            "evidence_excerpt": turn.evidence_excerpt[:1000],
        }
        for turn in scored_turns
    ]

    try:
        generated_content = await generate_study_report(
            turns=turn_payload,
            difficulty=interview_session.difficulty,
            focus=interview_session.focus,
            overall_score=overall_score,
            rubric_averages=rubric_averages,
        )

    except ReportGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    report_generated_at = datetime.now(timezone.utc)

    report = InterviewReportResponse(
        session_id=interview_session.id,
        repository_url=interview_session.repository_url,
        commit_sha=interview_session.commit_sha,
        questions_answered=len(scored_turns),
        overall_score=overall_score,
        rubric_averages=rubric_averages,
        summary=generated_content.summary,
        strengths=generated_content.strengths,
        development_areas=generated_content.development_areas,
        study_plan=generated_content.study_plan,
        evaluation_limitations=(
            generated_content.evaluation_limitations
        ),
        report_generated_at=report_generated_at,
    )

    # Persist the serialized report for future retrieval.
    interview_session.report = report.model_dump(mode="json")
    interview_session.report_generated_at = report_generated_at

    try:
        db.commit()
        db.refresh(interview_session)

    except SQLAlchemyError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save the interview report.",
        ) from exc

    return report