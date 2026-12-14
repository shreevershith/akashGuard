import asyncio

from agent.config import settings
from agent.notifier import TelegramNotifier


def test_routine_messages_are_silent_and_problems_are_throttled(monkeypatch):
    sent = []

    async def fake_send(text, parse_mode=None):
        sent.append(text)
        return True

    monkeypatch.setattr(settings, "telegram_failures_only", True)

    async def run():
        notifier = TelegramNotifier()
        notifier.send_message = fake_send
        await notifier.notify_first_failure("chatbot", "x")
        await notifier.notify_threshold_hit("chatbot", 3, 3)
        await notifier.notify_llm_decision("chatbot", {})
        await notifier.notify_recovery_complete("chatbot", {})
        assert await notifier.notify_problem("chatbot", "recovery failed")
        assert not await notifier.notify_problem("chatbot", "recovery failed")
        await notifier.close()

    asyncio.run(run())
    assert len(sent) == 1
