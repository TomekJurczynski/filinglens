"""Unified error format: {"error": {"code", "message", "request_id"}} (docs/03, 6.3)."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from filinglens.core.api_schemas import ErrorBody, ErrorResponse
from filinglens.core.llm import LLMInvalidOutputError, LLMUnavailableError
from filinglens.retrieval.retriever import ModeNotAvailableError

REQUEST_ID_HEADER = "X-Request-ID"
TRACE_ID_HEADER = "X-Trace-Id"  # same value as the request id: the trace of that request


class ApiError(Exception):
    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


def error_response(request: Request, code: str, status: int, message: str) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "")
    body = ErrorResponse(error=ErrorBody(code=code, message=message, request_id=request_id))
    return JSONResponse(
        status_code=status, content=body.model_dump(), headers={REQUEST_ID_HEADER: request_id}
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, error: ApiError) -> JSONResponse:
        return error_response(request, error.code, error.status, error.message)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        where = ".".join(str(p) for p in first["loc"] if p != "body")
        return error_response(request, "validation_error", 422, f"{where}: {first['msg']}")

    @app.exception_handler(LLMUnavailableError)
    async def _llm_down(request: Request, error: LLMUnavailableError) -> JSONResponse:
        return error_response(request, "llm_unavailable", 502, str(error))

    @app.exception_handler(LLMInvalidOutputError)
    async def _llm_invalid(request: Request, error: LLMInvalidOutputError) -> JSONResponse:
        return error_response(request, "llm_invalid_output", 502, str(error))

    @app.exception_handler(ModeNotAvailableError)
    async def _mode(request: Request, error: ModeNotAvailableError) -> JSONResponse:
        return error_response(request, "validation_error", 422, str(error))
