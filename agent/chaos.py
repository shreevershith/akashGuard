"""
Spend guards and the public "Break it" demo: who may kill the demo service, how often,
and a replay of the last successful recovery.
"""
import hashlib
import json
import logging
import math
import time
from typing import Any

import httpx

import agent.database as db
import agent.event_bus as bus
from agent.config import settings

logger = logging.getLogger("akashguard.chaos")

DAY = 86400
TURNSTILE_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def recovery_blocked_reason(service_id: int | None = None) -> str | None:
    """Why the agent must not create another deployment right now, or None if it may."""
    if not settings.recovery_enabled:
        return "Recovery is switched off"
    since = time.time() - DAY
    if db.count_recovery_attempts(since) >= settings.max_redeploys_per_day:
        return "Daily redeploy limit reached"
    if service_id is not None and (
        db.count_recovery_attempts(since, service_id) >= settings.max_redeploys_per_service_per_day
    ):
        return "Daily redeploy limit reached for this service"
    return None


def _ip_hash(ip: str) -> str:
    return hashlib.sha256(f"{settings.turnstile_secret_key}:{ip}".encode()).hexdigest()


def _end_time(run: dict[str, Any]) -> float:
    """A run that never reported back counts as ended after the maximum run time."""
    return run["finished_at"] or run["started_at"] + settings.chaos_max_run_seconds


def state(ip: str) -> dict[str, Any]:
    """Whether this visitor may break the demo now, and if not, why and for how long."""
    if not (settings.chaos_enabled and settings.turnstile_site_key and settings.turnstile_secret_key):
        return {"available": False, "running": False, "retry_after": 0, "runs_left_today": 0,
                "reason": "The live button is switched off"}
    now = time.time()
    runs = db.get_chaos_runs(now - DAY)
    result: dict[str, Any] = {
        "available": False,
        "running": False,
        "reason": "",
        "retry_after": 0,
        "runs_left_today": max(0, settings.chaos_per_day - len(runs)),
    }

    def blocked(reason: str, until: float | None = None) -> dict[str, Any]:
        result["reason"] = reason
        if until:
            result["retry_after"] = max(0, math.ceil(until - now))
        return result

    if runs and not runs[0]["finished_at"] and now < _end_time(runs[0]):
        result["running"] = True
        return blocked("A recovery is running now. Watch it live")
    if runs:
        ready_at = _end_time(runs[0]) + settings.chaos_cooldown_seconds
        if now < ready_at:
            return blocked("Cooling down", ready_at)
    if len(runs) >= settings.chaos_per_day:
        return blocked("Today's runs are used up", runs[settings.chaos_per_day - 1]["started_at"] + DAY)
    visitor = _ip_hash(ip)
    mine = [r for r in runs if r["ip_hash"] == visitor]
    if len(mine) >= settings.chaos_per_ip_per_day:
        return blocked("You've had your run for today", mine[settings.chaos_per_ip_per_day - 1]["started_at"] + DAY)

    service = db.get_monitored_service(settings.demo_service_name)
    if not service or service["status"] != "healthy" or not service.get("current_dseq"):
        return blocked("The demo service isn't healthy yet")
    reason = recovery_blocked_reason(service["id"])
    if reason:
        return blocked(reason)

    result["available"] = True
    return result


def start(ip: str) -> tuple[str | None, dict[str, Any]]:
    """Claim a run. Returns (dseq to close, state). No await between check and insert,
    so two requests cannot both claim it in the single server process."""
    current = state(ip)
    if not current["available"]:
        return None, current
    service = db.get_monitored_service(settings.demo_service_name)
    assert service
    db.add_chaos_run(_ip_hash(ip), time.time())
    return service["current_dseq"], current


def finish(service_name: str, outcome: str) -> None:
    """Close the open run, if any, and keep its events for replay."""
    if service_name != settings.demo_service_name:
        return
    now = time.time()
    runs = db.get_chaos_runs(now - settings.chaos_max_run_seconds)
    run = next((r for r in runs if not r["finished_at"]), None)
    if not run:
        return
    events = [
        e for e in bus.get_recent_events(bus.MAX_RECENT)
        if e["timestamp"] >= run["started_at"] and e["data"].get("service", service_name) == service_name
    ]
    db.finish_chaos_run(run["id"], now, outcome, json.dumps(events, default=str))


def replay() -> dict[str, Any]:
    run = db.get_last_successful_chaos_run()
    if not run:
        return {"events": [], "started_at": None}
    return {"events": json.loads(run["events"] or "[]"), "started_at": run["started_at"]}


async def verify_turnstile(token: str, ip: str) -> bool:
    if not token:
        return False
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(TURNSTILE_URL, data={
                "secret": settings.turnstile_secret_key,
                "response": token,
                "remoteip": ip,
            })
            return bool(resp.json().get("success"))
    except Exception as exc:
        logger.warning("turnstile verification failed: %s", type(exc).__name__)
        return False
