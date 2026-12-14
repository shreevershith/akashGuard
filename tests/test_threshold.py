import asyncio

from agent.config import settings
from agent.main import AkashGuardAgent


def test_diagnosis_waits_for_the_failure_threshold(monkeypatch):
    asked = []
    state = {}

    class Checker:
        def evaluate_service_health(self, sid):
            return state["status"], [{"is_healthy": False}] * state["failures"]

    class Engine:
        async def diagnose(self, **kwargs):
            asked.append(kwargs["health_status"])
            return {"recommended_action": "wait", "confidence": 0.5, "diagnosis": "x"}

    class Notifier:
        def __getattr__(self, _):
            async def ignore(*args, **kwargs):
                return False
            return ignore

    agent = AkashGuardAgent.__new__(AkashGuardAgent)
    agent.health_checker, agent.diagnosis_engine, agent.notifier = Checker(), Engine(), Notifier()
    monkeypatch.setattr("agent.main.get_recent_health_checks", lambda *a, **k: [])
    svc = {"id": 999, "name": "threshold-test", "status": "healthy"}

    for failures in range(1, settings.failure_threshold + 1):
        state.update(failures=failures, status="down" if failures == settings.failure_threshold else "degraded")
        asyncio.run(agent._evaluate_and_act(svc))

    assert asked == ["down"]
