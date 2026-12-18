"""Bảng 5.56: POST /analyze (UC06). Declared with `def`: inference is CPU work, FastAPI runs it in
the thread pool (report 5.2.2). Nothing is stored in the database (TC-21)."""

import time
from functools import lru_cache

from fastapi import APIRouter, Request, Response

from app.core.config import get_settings
from app.core.errors import AppError, ErrorResponse
from app.core.latency import latency_recorder
from app.core.predictor import get_predictor
from app.core.rate_limit import RateLimiter
from app.core.security import decode_access_token
from app.schemas.analyze import AnalyzeRequest, AnalyzeResponse
from app.services.analysis import to_response

router = APIRouter(tags=["analyze"])
MAX_CHARS = 1000


@lru_cache
def get_rate_limiter() -> RateLimiter:
    return RateLimiter(get_settings().analyze_rate_limit_per_minute)


def _client_key(request: Request) -> str:
    """User id when a valid token is sent, otherwise the client IP (Hình 5.11)."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        claims = decode_access_token(auth[7:].strip())
        if claims is not None:
            return f"user:{claims.user_id}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


@router.post(
    "/analyze",
    responses={422: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
)
def analyze(data: AnalyzeRequest, request: Request, response: Response) -> AnalyzeResponse:
    text = data.text.strip()
    if not text or len(text) > MAX_CHARS:  # checked before the rate limit and the model
        raise AppError(
            422, "TEXT_INVALID", f"Nội dung cần phân tích phải có từ 1 đến {MAX_CHARS} ký tự."
        )
    wait = get_rate_limiter().check(_client_key(request))
    if wait is not None:
        raise AppError(
            429,
            "TOO_MANY_REQUESTS",
            "Bạn phân tích quá nhiều lần, vui lòng thử lại sau ít phút.",
            headers={"Retry-After": str(wait)},
        )
    start = time.perf_counter()
    [p] = get_predictor().predict([text])
    elapsed_ms = (time.perf_counter() - start) * 1000
    latency_recorder.record(elapsed_ms)  # latency_p95_ms (Bảng 5.55)
    response.headers["Server-Timing"] = f"inference;dur={elapsed_ms:.1f}"
    return to_response(p)
