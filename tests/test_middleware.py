from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.types import CallbackQuery

from ocean_bot.telegram import middleware as telegram_middleware
from ocean_bot.telegram.middleware import RateLimitMiddleware


async def test_rate_limit_stops_excess_events_per_user() -> None:
    middleware = RateLimitMiddleware(limit=2, window_seconds=60, clock=lambda: 100.0)
    handler = AsyncMock(return_value="handled")
    event = SimpleNamespace(from_user=SimpleNamespace(id=42))

    assert await middleware(handler, event, {}) == "handled"
    assert await middleware(handler, event, {}) == "handled"
    assert await middleware(handler, event, {}) is None
    assert handler.await_count == 2


def _tap(data: str) -> CallbackQuery:
    return CallbackQuery.model_validate(
        {
            "id": "callback-id",
            "from": {"id": 42, "is_bot": False, "first_name": "Tester"},
            "chat_instance": "private",
            "data": data,
        }
    )


async def test_one_answer_per_second_allows_120_items_and_setup_commands() -> None:
    now = 100.0
    middleware = RateLimitMiddleware(clock=lambda: now)
    handler = AsyncMock(return_value="handled")
    for data in ("consent:accept", "mode:ipip-120"):
        assert await middleware(handler, _tap(data), {}) == "handled"
    for i in range(120):
        assert await middleware(handler, _tap(f"a:run:ipip120-{i + 1:03}:4"), {}) == "handled"
        now += 1
    assert await middleware(handler, _tap("history:page:0"), {}) == "handled"


async def test_repeats_share_the_command_budget_and_both_windows_expire(monkeypatch) -> None:
    now = 100.0
    alerts = []

    async def capture(operation, action):
        assert action == "callback.answer.rate_limit"
        alerts.append(operation().text)

    monkeypatch.setattr(telegram_middleware._callback_delivery, "call", capture)
    middleware = RateLimitMiddleware(limit=1, answer_limit=2, clock=lambda: now)
    handler = AsyncMock(return_value="handled")
    assert await middleware(handler, _tap("a:run:ipc-01:5"), {}) == "handled"
    assert await middleware(handler, _tap("a:run:ipc-01:1"), {}) == "handled"
    now += 1
    assert await middleware(handler, _tap("a:run:ipc-01:5"), {}) is None
    assert await middleware(handler, _tap("a:run:ipc-02:4"), {}) == "handled"
    now += 58
    assert await middleware(handler, _tap("a:run:ipc-03:1"), {}) is None
    assert "59 seconds" in alerts[0] and "1 second." in alerts[1]
    now += 1
    assert await middleware(handler, _tap("a:run:ipc-03:1"), {}) == "handled"
    assert await middleware(handler, _tap("history:page:0"), {}) == "handled"
