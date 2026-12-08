"""Access control of the API: the `X-API-Key` header and a rate limit (docs/03, chapter 6).

Both live in one middleware, so a refused request costs nothing: no body is read, no model is
loaded and no LLM is called.

- With `API_KEY` set, every path except `/health` and `/ready` needs the header (container health
  checks have no key). With it empty there is no authorization, which `Settings` allows only
  outside `APP_ENV=prod`.
- `RATE_LIMIT` ("20/minute") limits the requests that spend money or CPU (POST). It is a sliding
  window per client address, kept in memory: it holds for ONE server process, which is how the
  application is run. `X-Forwarded-For` is not trusted.
"""

import hmac
import math
import re
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from filinglens.api.errors import error_response
from filinglens.config import Settings, parse_rate

__all__ = ["SlidingWindowLimiter", "install_security", "parse_rate"]

OPEN_PATHS = frozenset({"/health", "/ready"})
_LIMITED = re.compile(r"^/(ask|report|compare|ingest|ingest/edgar)/?$")


class SlidingWindowLimiter:
    """At most `limit` accepted hits per client in any `window_s` seconds."""

    def __init__(
        self, limit: int, window_s: float, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.limit = limit
        self.window_s = window_s
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._hits)

    def hit(self, client: str) -> float | None:
        """Record a request. `None` when it is allowed, else the seconds until the next one is.
        A refused request is not recorded, so hammering does not extend the block."""
        with self._lock:
            now = self._clock()
            expired = now - self.window_s
            for name in [n for n, hits in self._hits.items() if hits[-1] <= expired]:
                del self._hits[name]
            hits = self._hits.setdefault(client, deque())
            while hits and hits[0] <= expired:
                hits.popleft()
            if len(hits) >= self.limit:
                return hits[0] + self.window_s - now
            hits.append(now)
            return None


def _key_matches(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def install_security(app: FastAPI, settings: Settings) -> None:
    """Add the middleware. Call it before the request id middleware is added, so that the latter
    wraps it and refused requests carry a request id too."""
    rate = parse_rate(settings.rate_limit)
    limiter = SlidingWindowLimiter(*rate) if rate else None

    @app.middleware("http")
    async def security_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.scope["path"]
        if (
            settings.api_key
            and path not in OPEN_PATHS
            and not _key_matches(request.headers.get("X-API-Key", ""), settings.api_key)
        ):
            return error_response(
                request, "unauthorized", 401, "Missing or wrong X-API-Key header."
            )
        # `is not None`: the limiter defines __len__, so an empty one is falsy.
        if limiter is not None and request.method == "POST" and _LIMITED.match(path):
            wait = limiter.hit(request.client.host if request.client else "unknown")
            if wait is not None:
                response = error_response(
                    request,
                    "rate_limited",
                    429,
                    f"Too many requests: the limit is {settings.rate_limit}.",
                )
                response.headers["Retry-After"] = str(math.ceil(wait))
                return response
        return await call_next(request)
