"""Common error structure (report section 5.3.7).

Every error response has the shape:
    {"error": {"code": "OUT_OF_STOCK", "message": "...", "fields": {"quantity": "..."}}}
`code` is a machine-readable string, `message` is shown to the user (Vietnamese),
`fields` holds per-field details when relevant (validation errors).
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class ErrorBody(BaseModel):
    code: str
    message: str
    fields: dict[str, str] | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class AppError(Exception):
    """Raise from services/routers to return a structured error."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        fields: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.fields = fields
        self.headers = headers


# Default code and message for HTTP errors raised by the framework itself (e.g. unknown route).
_HTTP_DEFAULTS: dict[int, tuple[str, str]] = {
    400: ("BAD_REQUEST", "Yêu cầu không hợp lệ."),
    401: ("UNAUTHORIZED", "Bạn cần đăng nhập để tiếp tục."),
    403: ("FORBIDDEN", "Bạn không có quyền thực hiện thao tác này."),
    404: ("NOT_FOUND", "Không tìm thấy nội dung yêu cầu."),
    405: ("METHOD_NOT_ALLOWED", "Phương thức không được hỗ trợ."),
    409: ("CONFLICT", "Dữ liệu bị xung đột."),
    429: ("TOO_MANY_REQUESTS", "Bạn thao tác quá nhanh, vui lòng thử lại sau."),
}


def _response(
    status_code: int,
    code: str,
    message: str,
    fields: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, fields=fields))
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(exclude_none=True),
        headers=headers,
    )


def _field_path(loc: tuple[Any, ...]) -> str:
    # Drop the location prefix ("body", "query", "path"...) so fields match the client's names.
    parts = [str(p) for p in loc]
    if parts and parts[0] in {"body", "query", "path", "header", "cookie"}:
        parts = parts[1:]
    return ".".join(parts) or "request"


# Pydantic error type -> message shown under the input field.
_VALIDATION_MESSAGES: dict[str, str] = {
    "missing": "Trường này là bắt buộc.",
    "extra_forbidden": "Trường này không được hỗ trợ.",
    "string_too_short": "Cần ít nhất {min_length} ký tự.",
    "string_too_long": "Không được quá {max_length} ký tự.",
    "too_short": "Cần ít nhất {min_length} mục.",
    "too_long": "Không được quá {max_length} mục.",
    "greater_than": "Phải lớn hơn {gt}.",
    "greater_than_equal": "Phải từ {ge} trở lên.",
    "less_than": "Phải nhỏ hơn {lt}.",
    "less_than_equal": "Không được lớn hơn {le}.",
    "json_invalid": "Nội dung gửi lên không phải JSON hợp lệ.",
}


def _validation_message(err: dict[str, Any]) -> str:
    kind, msg, ctx = err.get("type", ""), err.get("msg", ""), err.get("ctx") or {}
    if kind == "value_error":
        if "email address" in msg:
            return "Email không hợp lệ."
        return msg.removeprefix("Value error, ")  # raised by our own validators, in Vietnamese
    template = _VALIDATION_MESSAGES.get(kind)
    return template.format(**ctx) if template else "Giá trị không hợp lệ."


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return _response(exc.status_code, exc.code, exc.message, exc.fields, exc.headers)


async def _validation_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    fields: dict[str, str] = {}
    for err in exc.errors():
        fields.setdefault(_field_path(tuple(err.get("loc", ()))), _validation_message(err))
    return _response(422, "VALIDATION_ERROR", "Dữ liệu không hợp lệ.", fields)


async def _http_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code, message = _HTTP_DEFAULTS.get(exc.status_code, (f"HTTP_{exc.status_code}", "Đã có lỗi."))
    return _response(exc.status_code, code, message, headers=getattr(exc, "headers", None))


async def _unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error", exc_info=exc)
    return _response(500, "INTERNAL_ERROR", "Hệ thống đang gặp sự cố, vui lòng thử lại sau.")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_handler)
    app.add_exception_handler(Exception, _unhandled_handler)


def use_error_schema_in_openapi(app: FastAPI) -> None:
    """Make OpenAPI describe 422 responses with ErrorResponse instead of FastAPI's default,
    so types generated for the Frontend match what the API actually returns."""
    from fastapi.openapi.utils import get_openapi

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        components["ErrorBody"] = ErrorBody.model_json_schema()
        components["ErrorResponse"] = {
            "title": "ErrorResponse",
            "type": "object",
            "properties": {"error": {"$ref": "#/components/schemas/ErrorBody"}},
            "required": ["error"],
        }
        ref = {"$ref": "#/components/schemas/ErrorResponse"}
        for path in schema.get("paths", {}).values():
            for op in path.values():
                resp = op.get("responses", {}).get("422")
                if resp:
                    resp["content"] = {"application/json": {"schema": ref}}
        components.pop("HTTPValidationError", None)
        components.pop("ValidationError", None)
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
