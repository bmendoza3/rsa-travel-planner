import logging
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("travel")


class AppError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        errors: list[dict[str, str]] | None = None,
    ):
        self.status, self.code, self.message = status, code, message
        self.details, self.errors = details, errors


def invalid(field: str, message: str) -> AppError:
    """Field-level validation error in the same shape as schema validation errors."""
    return AppError(
        422,
        "VALIDATION_ERROR",
        "The request is invalid.",
        errors=[{"field": field, "message": message}],
    )


def not_found(message: str = "Not found.") -> AppError:
    return AppError(404, "NOT_FOUND", message)


def _body(request: Request, code: str, message: str, **extra: Any) -> dict[str, Any]:
    rid = getattr(request.state, "request_id", None) or uuid.uuid4().hex
    return {"code": code, "message": message, "requestId": rid, **extra}


def _field(loc: tuple[Any, ...]) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path")]
    return parts[0] if parts else "body"


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        extra: dict[str, Any] = {"details": exc.details} if exc.details else {}
        if exc.errors:
            extra["errors"] = exc.errors
        return JSONResponse(_body(request, exc.code, exc.message, **extra), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "field": _field(tuple(e["loc"])),
                "message": str(e["msg"]).removeprefix("Value error, "),
            }
            for e in exc.errors()
        ]
        return JSONResponse(
            _body(request, "VALIDATION_ERROR", "The request is invalid.", errors=errors),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
        return JSONResponse(
            _body(request, code.get(exc.status_code, "ERROR"), "Request could not be processed."),
            status_code=exc.status_code,
            headers=dict(exc.headers or {}),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception(
            "unhandled error", extra={"request_id": getattr(request.state, "request_id", "")}
        )
        return JSONResponse(_body(request, "INTERNAL_ERROR", "Unexpected error."), status_code=500)


def precondition_required() -> AppError:
    return AppError(
        428,
        "PRECONDITION_REQUIRED",
        'Send the trip version you edited from in an If-Match header, e.g. "3".',
    )
