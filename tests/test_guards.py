import time

import agent.chaos as chaos
import agent.database as db
from agent.config import settings


def test_one_run_at_a_time(healthy_demo):
    dseq, _ = chaos.start("1.1.1.1")
    assert dseq == "111"
    dseq, state = chaos.start("2.2.2.2")
    assert dseq is None and state["running"]


def test_cooldown_then_per_ip_limit(healthy_demo, monkeypatch):
    chaos.start("1.1.1.1")
    chaos.finish("chatbot", "success")
    state = chaos.state("2.2.2.2")
    assert state["reason"] == "Cooling down" and 1790 < state["retry_after"] <= 1800

    monkeypatch.setattr(settings, "chaos_cooldown_seconds", 0)
    assert not chaos.state("1.1.1.1")["available"]
    assert chaos.state("2.2.2.2")["available"]


def test_daily_cap(healthy_demo, monkeypatch):
    monkeypatch.setattr(settings, "chaos_cooldown_seconds", 0)
    for i in range(3):
        assert chaos.start(f"10.0.0.{i}")[0]
        chaos.finish("chatbot", "success")
    state = chaos.state("10.0.0.9")
    assert not state["available"] and state["runs_left_today"] == 0


def test_abandoned_run_expires(healthy_demo, monkeypatch):
    monkeypatch.setattr(settings, "chaos_cooldown_seconds", 0)
    db.add_chaos_run("someone", time.time() - 1000)
    assert chaos.state("1.1.1.1")["available"]


def test_no_run_unless_demo_is_healthy():
    assert not chaos.state("1.1.1.1")["available"]


def test_redeploy_caps(healthy_demo, monkeypatch):
    db.record_recovery_attempt(healthy_demo, time.time())
    assert chaos.recovery_blocked_reason(healthy_demo) is None
    db.record_recovery_attempt(healthy_demo, time.time())
    assert chaos.recovery_blocked_reason(healthy_demo)
    assert not chaos.state("1.1.1.1")["available"]
    assert chaos.recovery_blocked_reason(healthy_demo + 1) is None

    db.record_recovery_attempt(healthy_demo + 1, time.time())
    assert chaos.recovery_blocked_reason(healthy_demo + 1)  # global cap


def test_kill_switch(monkeypatch):
    monkeypatch.setattr(settings, "recovery_enabled", False)
    assert chaos.recovery_blocked_reason()


def test_successful_run_is_replayable(healthy_demo):
    import agent.event_bus as bus

    chaos.start("1.1.1.1")
    bus.emit("recovery_start", {"service": "chatbot"})
    bus.emit("health_check", {"service": "someone-else"})
    chaos.finish("chatbot", "success")
    types = [e["type"] for e in chaos.replay()["events"]]
    assert types == ["recovery_start"]
