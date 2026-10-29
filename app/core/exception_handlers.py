import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.services.repository_analyzer import RepositoryFetchError

from app.services.question_generator import (
    LLMConfigurationError,
    LLMServiceError,
)

from app.services.answer_evaluator import (
    AnswerEvaluatorConfigurationError,
    AnswerEvaluatorError,
)

from app.services.report_generator import ReportGenerationError


logger = logging.getLogger("app.errors")


def error_response(
    request: Request,
    status_code: int,
    detail: str,
) -> JSONResponse:
    """
    Build a consistent error response without exposing
    internal exception details.
    """

    request_id = getattr(
        request.state,
        "request_id",
        None,
    )

    content = {"detail": detail}
    headers = {}

    if request_id:
        content["request_id"] = request_id
        headers["X-Request-ID"] = request_id

    return JSONResponse(
        status_code=status_code,
        content=content,
        headers=headers,
    )


async def repository_error_handler(
    request: Request,
    exc: RepositoryFetchError,
) -> JSONResponse:
    """
    Preserve the safe status code and detail supplied by
    the repository analyzer.
    """

    logger.warning(
        "repository_fetch_failed "
        "request_id=%s path=%s status_code=%s",
        getattr(request.state, "request_id", None),
        request.url.path,
        exc.status_code,
    )

    return error_response(
        request,
        exc.status_code,
        exc.detail,
    )


async def ai_configuration_error_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.error(
        "ai_configuration_failed "
        "request_id=%s path=%s error_type=%s",
        getattr(request.state, "request_id", None),
        request.url.path,
        type(exc).__name__,
    )

    return error_response(
        request,
        503,
        "The AI service is not configured correctly.",
    )


async def ai_service_error_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.warning(
        "ai_service_failed "
        "request_id=%s path=%s error_type=%s",
        getattr(request.state, "request_id", None),
        request.url.path,
        type(exc).__name__,
    )

    return error_response(
        request,
        502,
        "The AI service could not complete the request.",
    )


async def database_error_handler(
    request: Request,
    exc: SQLAlchemyError,
) -> JSONResponse:
    """
    Handle uncaught SQLAlchemy errors without returning
    SQL statements, connection details, or query parameters.
    """

    logger.error(
        "database_operation_failed "
        "request_id=%s path=%s error_type=%s",
        getattr(request.state, "request_id", None),
        request.url.path,
        type(exc).__name__,
    )

    return error_response(
        request,
        500,
        "A database operation failed.",
    )


async def unexpected_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.error(
        "unexpected_server_error "
        "request_id=%s method=%s path=%s error_type=%s",
        getattr(request.state, "request_id", None),
        request.method,
        request.url.path,
        type(exc).__name__,
        # Log the traceback in the local backend terminal only.
        exc_info=(type(exc), exc, exc.__traceback__),
    )

    return error_response(
        request,
        500,
        "An unexpected server error occurred.",
    )

def register_exception_handlers(app: FastAPI) -> None:
    """
    Register application-wide exception handlers.

    Existing route-level HTTPException responses continue
    to use their existing status codes and details.
    """

    app.add_exception_handler(
        RepositoryFetchError,
        repository_error_handler,
    )

    app.add_exception_handler(
        LLMConfigurationError,
        ai_configuration_error_handler,
    )

    app.add_exception_handler(
        AnswerEvaluatorConfigurationError,
        ai_configuration_error_handler,
    )

    app.add_exception_handler(
        LLMServiceError,
        ai_service_error_handler,
    )

    app.add_exception_handler(
        AnswerEvaluatorError,
        ai_service_error_handler,
    )

    app.add_exception_handler(
        ReportGenerationError,
        ai_service_error_handler,
    )

    app.add_exception_handler(
        SQLAlchemyError,
        database_error_handler,
    )

    app.add_exception_handler(
        Exception,
        unexpected_exception_handler,
    )