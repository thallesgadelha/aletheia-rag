"""Liveness and readiness probes.

* ``/health/live``  — the process is up. Never touches dependencies.
* ``/health/ready`` — every dependency answers within the timeout. Returns 503 otherwise,
  so a load balancer or orchestrator stops routing traffic to this instance.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel

logger = logging.getLogger(__name__)

ReadinessCheck = Callable[[], Awaitable[None]]

router = APIRouter(prefix="/health", tags=["health"])


class LivenessReport(BaseModel):
    status: Literal["ok"] = "ok"


class CheckResult(BaseModel):
    status: Literal["ok", "fail"]
    latency_ms: float
    # Only the exception type is exposed; details go to the logs, not to API clients.
    error: str | None = None


class ReadinessReport(BaseModel):
    status: Literal["ok", "fail"]
    checks: dict[str, CheckResult]


async def _run_check(name: str, check: ReadinessCheck, timeout_s: float) -> CheckResult:
    started = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_s):
            await check()
    except Exception as exc:
        logger.warning("readiness check failed", extra={"check": name, "error": repr(exc)})
        return CheckResult(
            status="fail",
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            error=type(exc).__name__,
        )
    return CheckResult(status="ok", latency_ms=round((time.perf_counter() - started) * 1000, 2))


async def run_readiness_checks(
    checks: Mapping[str, ReadinessCheck], timeout_s: float
) -> ReadinessReport:
    names = list(checks)
    results = await asyncio.gather(*(_run_check(n, checks[n], timeout_s) for n in names))
    by_name = dict(zip(names, results, strict=True))
    overall: Literal["ok", "fail"] = "ok" if all(r.status == "ok" for r in results) else "fail"
    return ReadinessReport(status=overall, checks=by_name)


@router.get("/live", response_model=LivenessReport)
async def live() -> LivenessReport:
    return LivenessReport()


@router.get(
    "/ready",
    response_model=ReadinessReport,
    responses={503: {"model": ReadinessReport}},
)
async def ready(request: Request, response: Response) -> ReadinessReport:
    report = await run_readiness_checks(
        request.app.state.readiness_checks,
        timeout_s=request.app.state.settings.readiness_timeout_seconds,
    )
    if report.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
