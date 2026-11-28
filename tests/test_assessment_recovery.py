from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import Update
from sqlalchemy.ext.asyncio import create_async_engine

from ocean_bot.application.assessments import AssessmentService
from ocean_bot.application.interactions import AssessmentInteraction
from ocean_bot.domain.assessment import AssessmentStatus
from ocean_bot.domain.catalog import load_bundled_questionnaires
from ocean_bot.infrastructure.database import Base, SqlAssessmentRepository, session_factory
from ocean_bot.telegram import handlers


class Telegram:
    def __init__(self, interaction, monkeypatch):
        self.now = datetime(2026, 1, 1, tzinfo=UTC)
        self.delivery = AsyncMock()
        self.acknowledge = AsyncMock()
        self.bot = Bot("123456:test-token")
        self.router = Dispatcher(interaction=interaction, data_rights=SimpleNamespace())
        self.router.include_router(handlers.create_router())
        monkeypatch.setattr(handlers, "datetime", SimpleNamespace(now=lambda _: self.now))
        monkeypatch.setattr(handlers, "_message_delivery", SimpleNamespace(call=self.delivery))
        monkeypatch.setattr(handlers, "_callback_delivery", SimpleNamespace(call=self.acknowledge))

    async def send(self, *, text=None, callback=None):
        message = {
            "message_id": 1,
            "date": 0,
            "chat": {"id": 42, "type": "private"},
            "from": {"id": 42, "is_bot": False, "first_name": "Test"},
            "text": text or "Earlier bot message",
        }
        payload = {"update_id": 1}
        if callback is None:
            payload["message"] = message
        else:
            payload["callback_query"] = {
                "id": "callback",
                "from": message["from"],
                "chat_instance": "private",
                "message": message,
                "data": callback,
            }
        self.delivery.reset_mock()
        self.acknowledge.reset_mock()
        await self.router.feed_update(self.bot, Update.model_validate(payload))
        self.delivery.assert_awaited_once()
        if callback is not None:
            self.acknowledge.assert_awaited_once()
            assert self.delivery.await_args.args[1] == "message.edit_text"
        operation = self.delivery.await_args.args[0]
        markup = operation.keywords.get("reply_markup")
        buttons = {
            button.text: button.callback_data
            for row in (markup.inline_keyboard if markup else ())
            for button in row
        }
        return operation.args[0], buttons


@pytest.fixture
async def journey(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    repository = SqlAssessmentRepository(session_factory(engine))
    questionnaires = load_bundled_questionnaires()
    service = AssessmentService(repository, questionnaires)
    interaction = AssessmentInteraction(
        service, SimpleNamespace(record=AsyncMock()), questionnaires
    )
    telegram = Telegram(interaction, monkeypatch)
    await service.accept_terms(42, "en", telegram.now)
    try:
        yield telegram, service, repository, questionnaires["ipip-120"]
    finally:
        await telegram.bot.session.close()
        await engine.dispose()


async def test_cancel_from_earlier_message_preserves_all_answers_until_confirmed(journey):
    telegram, service, repository, form = journey
    assessment = await service.start(42, form.id, telegram.now)
    original_cancel = f"c:{assessment.id}"
    expected_answers = tuple((item.id, 4) for item in form.items[:118])
    for item_id, answer in expected_answers:
        await service.answer(42, assessment.id, item_id, answer, telegram.now)

    text, buttons = await telegram.send(callback=original_cancel)
    assert "118 saved answers" in text
    assert "/test" in text
    assert "30 days" in text
    assert set(buttons) == {"Keep answering", "End assessment"}
    assert all(len(callback.encode()) <= 64 for callback in buttons.values())

    text, _ = await telegram.send(callback=buttons["Keep answering"])
    assert "Question 119 of 120" in text
    stored = await repository.get_assessment(assessment.id)
    assert stored.assessment.answers == expected_answers

    _, final_buttons = await telegram.send(callback=original_cancel)
    text, _ = await telegram.send(callback=final_buttons["End assessment"])
    assert "Assessment cancelled" in text
    assert await service.resume(42, telegram.now) is None


async def test_old_confirmation_cannot_end_assessment_after_progress_changes(journey):
    telegram, service, repository, form = journey
    assessment = await service.start(42, form.id, telegram.now)
    _, buttons = await telegram.send(callback=f"c:{assessment.id}")
    answer_data = f"a:{assessment.id}:{form.items[0].id}:4"
    text, _ = await telegram.send(callback=answer_data)
    assert "Question 2 of 120" in text

    text, recovery = await telegram.send(callback=buttons["End assessment"])
    assert "out of date" in text
    text, _ = await telegram.send(callback=recovery["Open /test"])
    assert "Question 2 of 120" in text
    stored = await repository.get_assessment(assessment.id)
    assert stored.assessment.answers == ((form.items[0].id, 4),)


@pytest.mark.parametrize("background_cleanup", [False, True])
async def test_expired_answer_retry_and_test_command_offer_a_fresh_assessment(
    journey, background_cleanup
):
    telegram, service, repository, form = journey
    assessment = await service.start(42, form.id, telegram.now)
    answer_data = f"a:{assessment.id}:{form.items[0].id}:4"
    await telegram.send(callback=answer_data)
    telegram.now += timedelta(days=31)
    if background_cleanup:
        await service.expire_incomplete_before(telegram.now - timedelta(days=30), telegram.now)

    text, buttons = await telegram.send(callback=answer_data)
    assert "expired after 30 days" in text
    text, modes = await telegram.send(callback=buttons["Open /test"])
    assert "Choose an assessment" in text
    assert "expired after 30 days" in text
    text, _ = await telegram.send(text="/test")
    assert "expired after 30 days" in text
    text, _ = await telegram.send(callback=next(iter(modes.values())))
    assert "Question 1" in text
    stored = await repository.get_assessment(assessment.id)
    assert stored.assessment.status is AssessmentStatus.EXPIRED
    assert stored.assessment.answers == ((form.items[0].id, 4),)


async def test_old_picker_identifies_the_form_that_is_already_in_progress(journey):
    telegram, service, _, form = journey
    assessment = await service.start(42, form.id, telegram.now)
    await service.answer(42, assessment.id, form.items[0].id, 4, telegram.now)

    text, _ = await telegram.send(callback="mode:mini-ipip-20")

    assert "Resuming" in text
    assert form.title in text
    assert "Question 2 of 120" in text
