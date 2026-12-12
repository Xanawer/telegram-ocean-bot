from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from math import ceil
from time import monotonic
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from ocean_bot.telegram.callbacks import decode_callback
from ocean_bot.telegram.delivery import TelegramDelivery

_callback_delivery = TelegramDelivery(max_per_second=50)
_message_delivery = TelegramDelivery(max_per_second=25)


class UserActionLocks:
    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}

    @asynccontextmanager
    async def hold(self, user_id: int) -> AsyncGenerator[None, None]:
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            yield


class UserActionLockMiddleware(BaseMiddleware):
    """Serialize a user's commands with their callbacks.

    Commands such as /test can import remote state for the user; holding the same lock as
    the deletion callback keeps that import from landing after the user's deletion.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        locks = data.get("action_locks")
        user = getattr(event, "from_user", None)
        if not isinstance(locks, UserActionLocks) or user is None:
            return await handler(event, data)
        async with locks.hold(user.id):
            return await handler(event, data)


type AnswerKey = tuple[str, str]


def _answer_key(event: TelegramObject) -> AnswerKey | None:
    """Keep only the run and item identifiers. Never cache a rating."""
    if not isinstance(event, CallbackQuery) or not event.data:
        return None
    try:
        intent = decode_callback(event.data)
    except ValueError:
        return None
    if intent.action != "answer" or len(intent.values) != 3:
        return None
    run, item, rating = intent.values
    return (run, item) if rating in {"1", "2", "3", "4", "5"} else None


class RateLimitMiddleware(BaseMiddleware):
    """Allow steady progress without charging each new item to the command budget."""

    def __init__(
        self,
        limit: int = 30,
        window_seconds: float = 60,
        clock: Callable[[], float] = monotonic,
        *,
        answer_limit: int = 90,
    ) -> None:
        if limit < 1 or answer_limit < 1 or window_seconds <= 0:
            raise ValueError("Rate limit and window must be positive")
        self._limit = limit
        self._answer_limit = answer_limit
        self._window_seconds = window_seconds
        self._clock = clock
        self._events: defaultdict[int, deque[tuple[float, AnswerKey | None]]] = defaultdict(deque)
        self._next_cleanup = 0.0

    def _retry_after(self, user_id: int, key: AnswerKey | None) -> int:
        now = self._clock()
        cutoff = now - self._window_seconds
        if now >= self._next_cleanup:
            for uid in [uid for uid, q in self._events.items() if q[-1][0] <= cutoff]:
                del self._events[uid]
            self._next_cleanup = now + self._window_seconds

        events = self._events[user_id]
        while events and events[0][0] <= cutoff:
            events.popleft()
        if key is not None and any(key == previous for _, previous in events):
            key = None  # Repeated taps and revised answers use the normal budget.
        limit = self._limit if key is None else self._answer_limit
        times = [t for t, k in events if (k is None) == (key is None)]
        if len(times) >= limit:
            return max(1, ceil(times[0] - cutoff))
        events.append((now, key))
        return 0

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is None:
            return await handler(event, data)
        wait = self._retry_after(user.id, _answer_key(event))
        if wait:
            message = (
                f"Too many requests. Try again in {wait} {'second' if wait == 1 else 'seconds'}."
            )
            if isinstance(event, CallbackQuery):
                await _callback_delivery.call(
                    lambda: event.answer(message, show_alert=True),
                    "callback.answer.rate_limit",
                )
            elif isinstance(event, Message):
                await _message_delivery.call(
                    lambda: event.answer(message),
                    "message.answer.rate_limit",
                )
            return None
        return await handler(event, data)
