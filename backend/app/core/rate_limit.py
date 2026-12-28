import time
from collections import defaultdict, deque

from app.core.config import settings
from app.core.errors import AppError

_hits: dict[str, deque[float]] = defaultdict(deque)


def check_rate_limit(key: str) -> None:
    """In-memory fixed-window limiter. Suitable for a single-process MVP deployment.

    In multi-worker production use a reverse-proxy limit or shared storage.
    """
    now = time.monotonic()
    window = settings.login_rate_window_seconds
    bucket = _hits[key]
    while bucket and bucket[0] <= now - window:
        bucket.popleft()
    if len(bucket) >= settings.login_rate_limit:
        retry_after = max(1, int(window - (now - bucket[0])))
        raise AppError(
            "Слишком много попыток входа. Попробуйте позже",
            code="RATE_LIMITED",
            status_code=429,
            details={"retry_after_seconds": retry_after},
        )
    bucket.append(now)


def reset_rate_limits() -> None:
    _hits.clear()
