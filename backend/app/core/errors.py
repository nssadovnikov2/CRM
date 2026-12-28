import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("app.errors")


class AppError(Exception):
    status_code: int = 400
    code: str = "BAD_REQUEST"
    message: str = "Некорректный запрос"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: Any = None,
    ) -> None:
        self.message = message or self.__class__.message
        self.code = code or self.__class__.code
        self.status_code = status_code or self.__class__.status_code
        self.details = details
        super().__init__(self.message)


class BadRequestError(AppError):
    status_code = 400
    code = "BAD_REQUEST"
    message = "Некорректный запрос"


class UnauthorizedError(AppError):
    status_code = 401
    code = "UNAUTHENTICATED"
    message = "Требуется авторизация"


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"
    message = "Недостаточно прав"


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"
    message = "Объект не найден"


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"
    message = "Конфликт состояния"


class ValidationAppError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"
    message = "Ошибка валидации данных"


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details,
                "request_id": _request_id(request),
            }
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(
            request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        fields: list[dict[str, str]] = []
        for err in exc.errors():
            loc = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path")]
            fields.append(
                {
                    "path": ".".join(loc) if loc else "body",
                    "message": str(err.get("msg", "Некорректное значение")),
                    "type": str(err.get("type", "value_error")),
                }
            )
        return error_response(
            request,
            status_code=422,
            code="VALIDATION_ERROR",
            message="Ошибка валидации данных",
            details={"fields": fields},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return error_response(
                request, status_code=404, code="NOT_FOUND", message="Ресурс не найден"
            )
        if exc.status_code == 405:
            return error_response(
                request, status_code=405, code="METHOD_NOT_ALLOWED", message="Метод не поддерживается"
            )
        detail = exc.detail if isinstance(exc.detail, str) else "Ошибка запроса"
        return error_response(
            request,
            status_code=exc.status_code,
            code="HTTP_ERROR",
            message=detail,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled error",
            extra={"request_id": _request_id(request), "path": request.url.path},
        )
        return error_response(
            request,
            status_code=500,
            code="INTERNAL_ERROR",
            message="Внутренняя ошибка сервера",
        )
