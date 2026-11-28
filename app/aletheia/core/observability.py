"""Request IDs, access logs and Prometheus metrics.

* Every request gets an ID — taken from ``X-Request-ID`` (nginx sets one) or generated — that is
  returned in the response header and attached to every log line written while handling it.
* One access-log line per request: method, route template, status, duration. Never bodies.
* Metrics are process-local Prometheus collectors, exposed on ``/metrics`` by the API and on a
  separate port by the worker. ``/metrics`` is not routed by the public nginx.
"""

import logging
import re
import time
import uuid
from contextvars import ContextVar

from prometheus_client import Counter, Histogram
from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

access_log = logging.getLogger("aletheia.access")

# ---------------------------------------------------------------- metrics

HTTP_REQUESTS = Counter(
    "aletheia_http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "aletheia_http_request_duration_seconds",
    "Time to first response byte (streams: time to headers)",
    ["route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
RETRIEVAL_LATENCY = Histogram(
    "aletheia_retrieval_duration_seconds",
    "Retriever.search wall time",
    ["mode", "rerank"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
ANSWERS = Counter("aletheia_answers_total", "Answers by outcome", ["status", "model"])
ANSWER_TOKENS = Counter(
    "aletheia_answer_tokens_total", "LLM tokens", ["model", "kind"]
)  # kind: input | output | cache_read | cache_write
ANSWER_COST = Counter(
    "aletheia_answer_cost_usd_total", "LLM cost in USD per tenant", ["tenant", "model"]
)
INGEST_JOBS = Counter("aletheia_ingest_jobs_total", "Ingestion jobs by outcome", ["outcome"])


# ---------------------------------------------------------------- logging


class RequestIdFilter(logging.Filter):
    """Adds ``request_id`` to every record emitted inside a request."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            rid = request_id_var.get()
            if rid is not None:
                record.request_id = rid
        return True


# ---------------------------------------------------------------- middleware


class RequestContextMiddleware:
    """Pure ASGI (no BaseHTTPMiddleware), so Server-Sent Events stream untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope.get("headers", [])).get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                message = {**message, "headers": headers}
                route = _route(scope)
                HTTP_LATENCY.labels(route).observe(time.perf_counter() - started)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            route = _route(scope)
            if scope["path"] != "/metrics":  # scrapes are not traffic
                HTTP_REQUESTS.labels(scope["method"], route, str(status)).inc()
                access_log.info(
                    "request",
                    extra={
                        "method": scope["method"],
                        "route": route,
                        "status": status,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    },
                )
            request_id_var.reset(token)


def _route(scope: Scope) -> str:
    """The route *template* (``/v1/documents/{document_id}``) — bounded metric cardinality."""
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"
