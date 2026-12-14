import asyncio

from agent.recovery_engine import RecoveryEngine


def test_failed_recovery_closes_the_new_deployment(monkeypatch):
    closed = []

    async def create(self, sdl):
        return {"dseq": "222", "manifest": "m"}

    async def no_bids(self, dseq):
        return []

    async def close(self, dseq):
        closed.append(dseq)
        return True

    monkeypatch.setattr(RecoveryEngine, "create_deployment", create)
    monkeypatch.setattr(RecoveryEngine, "get_bids", no_bids)
    monkeypatch.setattr(RecoveryEngine, "close_deployment", close)
    monkeypatch.setattr("agent.recovery_engine.settings.recovery_bid_wait_seconds", 0)

    result = asyncio.run(RecoveryEngine().recover_service(1, "sdl", old_dseq="111"))
    assert not result["success"]
    assert closed == ["111", "222"]
