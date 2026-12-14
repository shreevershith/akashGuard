from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.responses import StreamingResponse

import agent.chaos as chaos
import agent.database as db
import agent.event_bus as bus
from agent.config import settings

STATIC_DIR = Path(__file__).parent / "static"
MAX_SSE_CLIENTS = 200
logger = logging.getLogger("akashguard.api")

# ---------------------------------------------------------------------------
# Agent lifecycle — runs the monitoring loop inside the FastAPI process so the
# SSE event bus (in-memory queues) is shared with the API endpoints.
# ---------------------------------------------------------------------------

_agent_instance = None
_agent_task: asyncio.Task | None = None
_start_time = time.time()


async def _start_agent() -> None:
    global _agent_instance, _agent_task

    db.init_db()
    _register_demo_service()

    if not settings.agent_auto_monitor:
        return

    from agent.main import AkashGuardAgent

    _agent_instance = AkashGuardAgent()
    _agent_instance.running = True

    async def _loop() -> None:
        while _agent_instance.running:
            try:
                await _agent_instance.monitor_cycle()
            except Exception:
                pass
            await asyncio.sleep(settings.health_check_interval)

    _agent_task = asyncio.create_task(_loop())


def _register_demo_service() -> None:
    """Register the demo service once. With no DEMO_DSEQ the agent deploys it on first run."""
    name = settings.demo_service_name
    if not settings.demo_sdl_path or any(s["name"] == name for s in db.get_all_services()):
        return
    if settings.demo_dseq and not settings.demo_health_url:
        # A placeholder URL would fail its checks and replace a working deployment.
        raise RuntimeError("DEMO_DSEQ needs DEMO_HEALTH_URL")
    sdl = Path(settings.demo_sdl_path).read_text()
    sid = db.add_or_update_service(name, settings.demo_health_url or "http://0.0.0.0/health", sdl)
    if settings.demo_dseq:
        db.update_service_deployment(sid, settings.demo_dseq, "")
    logger.info("registered demo service %s", name)


async def _stop_agent() -> None:
    if _agent_instance:
        _agent_instance.running = False
    if _agent_task:
        _agent_task.cancel()
        try:
            await _agent_task
        except (asyncio.CancelledError, Exception):
            pass
    if _agent_instance:
        await _agent_instance._cleanup()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _start_agent()
    yield
    await _stop_agent()


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="AkashGuard",
    lifespan=lifespan,
    docs_url="/docs" if settings.enable_docs else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.enable_docs else None,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def require_admin(x_admin_token: str = Header(default="")) -> None:
    expected = settings.admin_token
    if not expected or not secrets.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="Admin token required")


def client_ip(request: Request) -> str:
    if settings.trust_cf_header and request.headers.get("cf-connecting-ip"):
        return request.headers["cf-connecting-ip"]
    return request.client.host if request.client else "unknown"


def _clamp(limit: int) -> int:
    return max(1, min(limit, 200))


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.get("/")
async def dashboard() -> FileResponse:
    return FileResponse(STATIC_DIR / "dashboard.html")


# ---------------------------------------------------------------------------
# Existing endpoints
# ---------------------------------------------------------------------------

@app.get("/api/services")
async def get_services() -> JSONResponse:
    # sdl_template carries env secrets: never serialise it.
    services = [
        {k: v for k, v in svc.items() if k != "sdl_template"}
        for svc in db.get_monitored_services()
    ]
    return JSONResponse({"services": services})


@app.get("/api/health-checks")
async def get_health_checks(service_id: int | None = None, limit: int = 50) -> JSONResponse:
    limit = _clamp(limit)
    if service_id:
        checks = db.get_recent_health_checks(service_id, limit)
        return JSONResponse({"health_checks": {"_": checks}})
    services = db.get_monitored_services()
    result = {}
    for svc in services:
        result[svc["name"]] = db.get_recent_health_checks(svc["id"], limit)
    return JSONResponse({"health_checks": result})


@app.get("/api/decisions")
async def get_decisions(limit: int = 20) -> JSONResponse:
    decisions = db.get_recent_decisions(_clamp(limit))
    return JSONResponse({"decisions": decisions})


# ---------------------------------------------------------------------------
# Status snapshot
# ---------------------------------------------------------------------------

@app.get("/api/status")
async def get_status() -> JSONResponse:
    services = db.get_monitored_services()
    enriched = []
    for svc in services:
        recent = db.get_recent_health_checks(svc["id"], limit=1)
        last_check = recent[0] if recent else None
        enriched.append({
            "name": svc["name"],
            "status": svc.get("status", "unknown"),
            "health_url": svc.get("health_url", ""),
            "dseq": svc.get("current_dseq"),
            "provider": svc.get("current_provider"),
            "last_check": last_check.get("checked_at") if last_check else None,
            "last_response_time_ms": last_check.get("response_time_ms") if last_check else None,
            "consecutive_failures": svc.get("consecutive_failures", 0),
        })

    return JSONResponse({
        "services": enriched,
        "recent_events": bus.get_recent_events(50),
        "agent_status": "running" if _agent_instance and _agent_instance.running else "stopped",
        "agent_uptime": round(time.time() - _start_time),
        "failure_threshold": settings.failure_threshold,
    })


# ---------------------------------------------------------------------------
# SSE event stream
# ---------------------------------------------------------------------------

@app.get("/api/events/stream")
async def event_stream():
    if bus.subscriber_count() >= MAX_SSE_CLIENTS:
        raise HTTPException(status_code=503, detail="Too many viewers, try again shortly")
    queue = bus.subscribe()

    async def generate():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=10.0)
                    yield f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield f"event: heartbeat\ndata: {json.dumps({'type': 'heartbeat', 'data': {}, 'timestamp': time.time()})}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Kill service (close Akash deployment)
# ---------------------------------------------------------------------------

@app.post("/api/services/{service_name}/kill", dependencies=[Depends(require_admin)])
async def kill_service(service_name: str) -> JSONResponse:
    svc = db.get_monitored_service(service_name)
    if not svc:
        return JSONResponse({"error": f"Service '{service_name}' not found"}, status_code=404)

    dseq = svc.get("current_dseq")
    if not dseq:
        return JSONResponse({"error": f"Service '{service_name}' has no deployment to kill"}, status_code=400)

    if await _close_service_deployment(service_name, dseq):
        return JSONResponse({"status": "killed", "dseq": dseq, "service": service_name})
    return JSONResponse({"status": "kill_failed", "dseq": dseq, "error": "Failed to close deployment"}, status_code=500)


async def _close_service_deployment(service_name: str, dseq: str) -> bool:
    bus.emit("service_killed", {
        "service": service_name,
        "dseq": dseq,
        "detail": f"Deployment DSEQ {dseq} killed on request",
    })
    from agent.recovery_engine import RecoveryEngine
    engine = RecoveryEngine()
    try:
        return await engine.close_deployment(dseq)
    finally:
        await engine.close()


# ---------------------------------------------------------------------------
# Public "Break it" button
# ---------------------------------------------------------------------------

@app.get("/api/chaos")
async def chaos_state(request: Request) -> JSONResponse:
    return JSONResponse({
        **chaos.state(client_ip(request)),
        "site_key": settings.turnstile_site_key,
        "service": settings.demo_service_name,
    })


@app.get("/api/chaos/replay")
async def chaos_replay() -> JSONResponse:
    return JSONResponse(chaos.replay())


@app.post("/api/chaos/break")
async def chaos_break(request: Request) -> JSONResponse:
    try:
        token = str((await request.json()).get("turnstile_token", ""))
    except Exception:
        token = ""
    ip = client_ip(request)
    # Don't spend a Turnstile round trip when no run can start anyway.
    current = chaos.state(ip)
    if not current["available"]:
        return JSONResponse(current, status_code=429)
    if not await chaos.verify_turnstile(token, ip):
        return JSONResponse({"available": False, "reason": "Human check failed, try again"}, status_code=403)

    dseq, state = chaos.start(ip)
    if not dseq:
        return JSONResponse(state, status_code=429)

    name = settings.demo_service_name
    if not await _close_service_deployment(name, dseq):
        chaos.finish(name, "kill_failed")
        return JSONResponse({"available": False, "reason": "Could not close the deployment"}, status_code=502)
    return JSONResponse({"status": "killed", "service": name})


# ---------------------------------------------------------------------------
# Simulate failure
# ---------------------------------------------------------------------------

@app.post("/api/services/{service_name}/simulate-failure", dependencies=[Depends(require_admin)])
async def simulate_failure(service_name: str) -> JSONResponse:
    if not settings.simulate_enabled:
        raise HTTPException(status_code=404, detail="Simulation is disabled")
    svc = db.get_monitored_service(service_name)
    if not svc:
        return JSONResponse({"error": f"Service '{service_name}' not found"}, status_code=404)

    from agent.main import simulate_failures
    simulate_failures[service_name] = 5

    bus.emit("health_check", {
        "service": service_name,
        "status": "simulated_failure",
        "status_code": None,
        "response_time_ms": None,
        "error": "Simulated failure activated - next 5 health checks will fail",
    })

    return JSONResponse({
        "status": "simulating",
        "service": service_name,
        "fake_failures_remaining": 5,
    })


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

@app.get("/api/stats")
async def get_stats() -> JSONResponse:
    services = db.get_monitored_services()

    total_checks = 0
    total_failures = 0
    for svc in services:
        checks = db.get_recent_health_checks(svc["id"], limit=1000)
        total_checks += len(checks)
        total_failures += sum(1 for c in checks if not c["is_healthy"])

    decisions = db.get_recent_decisions(limit=100)
    total_recoveries = sum(1 for d in decisions if d["action_taken"] == "redeploy")
    successful_recoveries = sum(1 for d in decisions if d["action_taken"] == "redeploy" and d.get("outcome") == "success")
    recovery_times = [
        d["downtime_seconds"] for d in decisions
        if d["action_taken"] == "redeploy" and d.get("outcome") == "success" and d.get("downtime_seconds")
    ]
    avg_recovery_time = round(sum(recovery_times) / len(recovery_times), 1) if recovery_times else None

    return JSONResponse({
        "total_health_checks": total_checks,
        "total_failures_detected": total_failures,
        "total_recoveries_attempted": total_recoveries,
        "total_recoveries_succeeded": successful_recoveries,
        "avg_recovery_time_seconds": avg_recovery_time,
        "agent_uptime_seconds": round(time.time() - _start_time),
        "monitoring_interval_seconds": settings.health_check_interval,
        "failure_threshold": settings.failure_threshold,
        # "llm_model": settings.akashml_model,
        "llm_model": settings.groq_model,
        "services_count": len(services),
    })

