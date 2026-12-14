import pytest

import agent.database as db
from agent.config import settings


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    """Each test gets its own database and known settings, independent of any .env."""
    values = {
        "db_path": str(tmp_path / "test.db"),
        "agent_auto_monitor": False,
        "demo_sdl_path": "",
        "demo_service_name": "chatbot",
        "admin_token": "test-admin",
        "simulate_enabled": False,
        "trust_cf_header": True,
        "recovery_enabled": True,
        "max_redeploys_per_day": 3,
        "max_redeploys_per_service_per_day": 2,
        "chaos_enabled": True,
        "chaos_cooldown_seconds": 1800,
        "chaos_per_ip_per_day": 1,
        "chaos_per_day": 3,
        "chaos_max_run_seconds": 900,
        "turnstile_site_key": "site",
        "turnstile_secret_key": "secret",
    }
    for key, value in values.items():
        monkeypatch.setattr(settings, key, value)
    db.init_db()


@pytest.fixture
def healthy_demo():
    sid = db.add_or_update_service("chatbot", "http://demo/health", "env:\n  - KEY=sdl-secret")
    db.update_service_deployment(sid, "111", "akash1provider")
    db.update_service_status(sid, "healthy")
    return sid
