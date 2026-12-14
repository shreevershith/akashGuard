import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("flask")

spec = importlib.util.spec_from_file_location("chatbot_app", Path(__file__).parents[1] / "chatbot" / "app.py")


def test_limits_and_bad_input(monkeypatch):
    monkeypatch.setenv("AKASHML_API_KEY", "test")
    monkeypatch.setenv("CHAT_MAX_PER_MINUTE", "2")
    chatbot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(chatbot)

    assert [chatbot._take_slot() for _ in range(3)] == [True, True, False]
    client = chatbot.app.test_client()
    assert "usage limit" in client.post("/chat", json={"message": "hi"}).json["response"]
    assert "under 300" in client.post("/chat", json={"message": "a" * 301}).json["response"]
    assert "send a message" in client.post("/chat", json={"message": 5}).json["response"]
