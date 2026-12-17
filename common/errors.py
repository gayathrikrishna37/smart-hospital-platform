"""Error taxonomy (section 7.9) and consistent error responses."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .context import correlation_id_var
from .logging import log
from .telemetry import metrics, record_error


class AppError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, detail=None):
        super().__init__(message)
        self.code, self.message, self.status, self.detail = code, message, status, detail


class InvalidEvent(Exception):
    pass


def not_found(what: str) -> AppError:
    return AppError("NOT_FOUND", f"{what} not found", 404)


def _body(code, message, detail=None):
    b = {"error": {"code": code, "message": message, "correlation_id": correlation_id_var.get()}}
    if detail:
        b["error"]["detail"] = detail
    return b


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        record_error(exc.code)
        level = "ERROR" if exc.status >= 500 else "WARNING"
        log("request.error", level, error_code=exc.code, status=exc.status,
            operation=f"{request.method} {request.url.path}")
        metrics.inc("sh.errors", code=exc.code)
        return JSONResponse(_body(exc.code, exc.message, exc.detail), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # strip submitted values so personal data never reaches logs or responses
        details = [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]
        metrics.inc("sh.errors", code="VALIDATION_ERROR")
        return JSONResponse(_body("VALIDATION_ERROR", "Invalid input", details), status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        record_error("INTERNAL_ERROR")
        log("request.unhandled", "ERROR", error_code="INTERNAL_ERROR", exception=type(exc).__name__,
            operation=f"{request.method} {request.url.path}")
        metrics.inc("sh.errors", code="INTERNAL_ERROR")
        return JSONResponse(_body("INTERNAL_ERROR", "Unexpected error"), status_code=500)
