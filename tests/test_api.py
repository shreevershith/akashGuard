import pytest
from fastapi.testclient import TestClient

import agent.api as api
import agent.chaos as chaos


@pytest.fixture
def client():
    with TestClient(api.app) as c:
        yield c


def test_public_routes_never_leak_sdl(client, healthy_demo):
    for path in ("/api/services", "/api/status", "/api/stats", "/api/decisions", "/api/chaos"):
        assert "sdl-secret" not in client.get(path).text, path


def test_admin_routes_need_token(client, healthy_demo, monkeypatch):
    for path in ("/api/services/chatbot/kill", "/api/services/chatbot/simulate-failure"):
        assert client.post(path).status_code == 403
        assert client.post(path, headers={"X-Admin-Token": "wrong"}).status_code == 403
    monkeypatch.setattr(api.settings, "admin_token", "")
    assert client.post("/api/services/chatbot/kill", headers={"X-Admin-Token": ""}).status_code == 403


def test_simulate_off_by_default(client, healthy_demo):
    r = client.post("/api/services/chatbot/simulate-failure", headers={"X-Admin-Token": "test-admin"})
    assert r.status_code == 404


def test_break_requires_human_check(client, healthy_demo, monkeypatch):
    async def reject(token, ip):
        return False

    monkeypatch.setattr(chaos, "verify_turnstile", reject)
    assert client.post("/api/chaos/break", json={}).status_code == 403


def test_break_closes_demo_once(client, healthy_demo, monkeypatch):
    closed = []

    async def accept(token, ip):
        return True

    async def close(name, dseq):
        closed.append(dseq)
        return True

    monkeypatch.setattr(chaos, "verify_turnstile", accept)
    monkeypatch.setattr(api, "_close_service_deployment", close)
    assert client.post("/api/chaos/break", json={"turnstile_token": "t"}).status_code == 200
    assert client.post("/api/chaos/break", json={"turnstile_token": "t"}).status_code == 429
    assert closed == ["111"]
