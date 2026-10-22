from fastapi import APIRouter, HTTPException

from app.schemas.interview import (
    InterviewEvidence,
    InterviewPreviewRequest,
    InterviewPreviewResponse,
)
from app.services.repository_analyzer import (
    RepositoryFetchError,
    fetch_repository_source,
)
from app.services.question_generator import (
    LLMConfigurationError,
    LLMServiceError,
    generate_first_question,
    select_code_evidence,
)


router = APIRouter(
    prefix="/interviews",
    tags=["interviews"],
)


@router.post(
    "/preview",
    response_model=InterviewPreviewResponse,
)
async def create_interview_preview(
    request: InterviewPreviewRequest,
) -> InterviewPreviewResponse:
    """Fetch a repository and generate its first interview question."""

    try:
        # Step 1: Fetch repository metadata and Python source files.
        repository = await fetch_repository_source(
            request.github_url
        )

        # Step 2: Select a real function, class, or module fragment.
        evidence = select_code_evidence(repository)

        # Step 3: Ask the LLM to create one grounded question.
        generated = await generate_first_question(
            repository=repository,
            evidence=evidence,
            difficulty=request.difficulty,
            focus=request.focus,
        )

    except RepositoryFetchError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        ) from exc

    except LLMConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    except LLMServiceError as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc),
        ) from exc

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
        evidence=InterviewEvidence(
            path=evidence.path,
            symbol=evidence.symbol,
            start_line=evidence.start_line,
            end_line=evidence.end_line,
            excerpt=evidence.excerpt,
        ),
    )