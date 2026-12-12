from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Update
from sqlalchemy.ext.asyncio import create_async_engine

from ocean_bot.application.analytics import AnalyticsService
from ocean_bot.application.assessments import AssessmentService
from ocean_bot.application.data_rights import UserDataRights, UserReferences
from ocean_bot.application.interactions import AssessmentInteraction
from ocean_bot.domain.catalog import load_bundled_questionnaires
from ocean_bot.domain.questionnaire import Item, Questionnaire, Trait
from ocean_bot.infrastructure.database import (
    Base,
    SqlAnalyticsRepository,
    SqlAssessmentRepository,
    SqlUserDataRightsRepository,
    session_factory,
)
from ocean_bot.telegram import handlers
from ocean_bot.telegram.callbacks import encode_callback


@pytest.fixture
async def saved_results():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = session_factory(engine)
    references = UserReferences("long-test-pepper")
    repository = SqlAssessmentRepository(sessions)
    analytics = AnalyticsService(SqlAnalyticsRepository(sessions), references)
    data_rights = UserDataRights(SqlUserDataRightsRepository(sessions), references)

    def connect(questionnaires):
        service = AssessmentService(repository, questionnaires)
        return service, AssessmentInteraction(service, analytics, questionnaires)

    try:
        yield connect, data_rights
    finally:
        await engine.dispose()


def _button(reply, label):
    return next(button.intent for row in reply.buttons for button in row if button.text == label)


def _view_button(reply, assessment_id):
    return next(
        button.intent
        for row in reply.buttons
        for button in row
        if button.intent.action == "result.view" and button.intent.values == (assessment_id,)
    )


async def test_same_day_results_delete_in_place_and_history_matches_export(
    saved_results, monkeypatch
) -> None:
    connect, data_rights = saved_results
    questionnaire = Questionnaire(
        "quick", "v1", "Quick", (Item("e1", "An item", Trait.EXTRAVERSION, False),)
    )
    service, interaction = connect({"quick": questionnaire})
    start = datetime(2026, 1, 1, 23, 59, 59, tzinfo=UTC)
    completed = start + timedelta(seconds=1)
    await service.accept_terms(42, "en", start)
    first = await service.start(42, "quick", start)
    await service.answer(42, first.id, "e1", 2, completed)
    second = await service.start(42, "quick", completed)
    await service.answer(42, second.id, "e1", 5, completed)
    callback_delivery = SimpleNamespace(call=AsyncMock())
    message_delivery = SimpleNamespace(call=AsyncMock())
    monkeypatch.setattr(handlers, "_callback_delivery", callback_delivery)
    monkeypatch.setattr(handlers, "_message_delivery", message_delivery)
    dispatcher = Dispatcher(interaction=interaction, data_rights=data_rights)
    dispatcher.include_router(handlers.create_router())

    async def tap(data, user_id=42):
        user = {"id": user_id, "is_bot": False, "first_name": "Test"}
        update = Update.model_validate(
            {
                "update_id": 1,
                "callback_query": {
                    "id": "tap",
                    "chat_instance": "private-chat",
                    "from": user,
                    "data": data,
                    "message": {
                        "message_id": 100,
                        "date": completed.timestamp(),
                        "chat": {"id": user_id, "type": "private"},
                        "text": "Saved result screen",
                    },
                },
            }
        )
        message_delivery.call.reset_mock()
        await dispatcher.feed_update(bot, update)
        message_delivery.call.assert_awaited_once()
        operation, action = message_delivery.call.await_args.args
        assert action == "message.edit_text"
        assert operation.func.__self__.message_id == 100
        markup = operation.keywords["reply_markup"]
        return operation.args[0], {
            button.text: button.callback_data
            for row in (markup.inline_keyboard if markup else [])
            for button in row
        }

    async with Bot("123456:test-token") as bot:
        history = (await interaction.history_page(42, 0)).replies[0]
        first_identity = f"Quick · 02 Jan 2026, 00:00:00 UTC\n<code>{first.id}</code>"
        assert first_identity in history.text
        assert f"Quick · 02 Jan 2026, 00:00:00 UTC\n<code>{second.id}</code>" in history.text

        view = encode_callback(_view_button(history, first.id))
        detail_text, detail_buttons = await tap(view)
        assert first_identity in detail_text
        assert "2.00 / 5" in detail_text
        examples = detail_buttons["Everyday examples"]
        example_text, example_buttons = await tap(examples)
        assert "quieter settings" in example_text and "2.00 / 5" in example_text
        assert await tap(example_buttons["Back to summary"]) == (detail_text, detail_buttons)
        unrelated_text, _ = await tap(examples, user_id=43)
        assert "quieter settings" not in unrelated_text and first.id not in unrelated_text
        delete = detail_buttons["Delete this result"]

        def reject_edit(operation, _action):
            raise TelegramBadRequest(method=operation(), message=rejection)

        message_delivery.call.side_effect = reject_edit
        rejection = (
            "Bad Request: message is not modified: "
            "specified new message content and reply markup are exactly the same"
        )
        await tap(view)
        rejection = "Bad Request: message can't be edited"
        with pytest.raises(TelegramBadRequest, match="message can't be edited"):
            await tap(view)
        message_delivery.call.side_effect = None

        confirmation, buttons = await tap(delete)
        assert first_identity in confirmation
        assert second.id not in confirmation
        assert "Earlier Telegram messages and downloaded exports stay with you." in confirmation

        kept, _ = await tap(buttons["Keep"])
        assert first_identity in kept
        exported = (await data_rights.export_user(42)).document["assessments"]
        assert {record["id"] for record in exported} == {first.id, second.id}

        _, buttons = await tap(delete)
        refreshed, _ = await tap(buttons["Delete result"])
        assert "Result deleted." in refreshed
        assert second.id in refreshed
        assert first.id not in refreshed
        exported = (await data_rights.export_user(42)).document["assessments"]
        assert [record["id"] for record in exported] == [second.id]

        stale, _ = await tap(f"result:delete:{first.id}")
        assert first.id not in stale
        assert second.id in stale


async def test_long_completion_shows_five_scores_then_one_traits_facets(saved_results) -> None:
    connect, data_rights = saved_results
    questionnaires = load_bundled_questionnaires()
    service, interaction = connect(questionnaires)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    await service.accept_terms(42, "en", now)
    current = (await interaction.choose_mode(42, "ipip-120", now)).replies[0]
    for _ in range(120):
        answer = next(
            button.intent
            for row in current.buttons
            for button in row
            if button.intent.action == "answer" and button.intent.values[-1] == "3"
        )
        assessment_id, item_id, _ = answer.values
        current = (await interaction.answer(42, assessment_id, item_id, 3, now)).replies[0]

    exported = (await data_rights.export_user(42)).document["assessments"][0]
    expected_domains = (
        "Openness",
        "Conscientiousness",
        "Extraversion",
        "Agreeableness",
        "Neuroticism",
    )
    for label in expected_domains:
        score = exported["scores"][label.lower()]
        assert f"<b>{label}</b>  {score:.2f} / 5" in current.text

    assert all(name not in current.text for name in exported["facet_scores"])
    assert "Saved results" in {button.text for row in current.buttons for button in row}
    assert all(
        len(encode_callback(button.intent).encode()) <= 64
        for row in current.buttons
        for button in row
    )
    facet_intent = _button(current, "Openness facets")
    facets = (await interaction.view_result(42, *facet_intent.values)).replies[0]
    displayed = {
        name: score
        for name, score in exported["facet_scores"].items()
        if f"• {name}: {score:.2f} / 5" in facets.text
    }
    assert set(displayed) == {
        "Imagination",
        "Artistic Interests",
        "Emotionality",
        "Adventurousness",
        "Intellect",
        "Liberalism",
    }
    summary = await interaction.view_result(42, *_button(facets, "Back to summary").values)
    assert summary.replies[0].text == current.text
    assert (await interaction.results(42)).replies[0].text == current.text


@pytest.mark.parametrize("old_first", [True, False])
async def test_mixed_versions_keep_stored_scores_and_delete_independently(
    saved_results, old_first
) -> None:
    connect, data_rights = saved_results
    old = Questionnaire(
        "quick", "v1", "Quick", (Item("e1", "Old", Trait.EXTRAVERSION, False, "Old facet"),)
    )
    current = replace(old, version="v2", items=(Item("e2", "New", Trait.OPENNESS, False),))
    service, _ = connect({"quick": old})
    start = datetime(2026, 1, 1, tzinfo=UTC)
    await service.accept_terms(42, "en", start)
    legacy = await service.start(42, "quick", start)
    await service.answer(42, legacy.id, "e1", 4, start)
    before = (await data_rights.export_user(42)).document["assessments"][0]

    service, interaction = connect({"quick": current})
    now = start + timedelta(days=1)
    latest = await service.start(42, "quick", now)
    await service.answer(42, latest.id, "e2", 2, now)
    history = (await interaction.history_page(42, 0)).replies[0]
    assert (
        "<b>Openness</b>  2.00 / 5"
        in (await interaction.view_result(42, *_view_button(history, latest.id).values))
        .replies[0]
        .text
    )
    legacy_reply = (
        await interaction.view_result(42, *_view_button(history, legacy.id).values)
    ).replies[0]
    assert "quick (v1)" in legacy_reply.text
    assert "<b>Extraversion</b>  4.00 / 5" in legacy_reply.text
    facets = await interaction.view_result(42, *_button(legacy_reply, "Saved facets").values)
    assert "• Old facet: 4.00 / 5" in facets.replies[0].text
    records = (await data_rights.export_user(42)).document["assessments"]
    assert next(record for record in records if record["id"] == legacy.id) == before

    first, second = (legacy, latest) if old_first else (latest, legacy)
    for result, remaining in ((first, [second.id]), (second, [])):
        confirmation = await interaction.request_result_delete(42, result.id)
        assert result.id in confirmation.replies[0].text
        deleted = await interaction.confirm_result_delete(
            42, *_button(confirmation.replies[0], "Delete result").values
        )
        assert "Result deleted." in deleted.replies[0].text
        records = (await data_rights.export_user(42)).document["assessments"]
        assert [record["id"] for record in records] == remaining


async def test_interpersonal_profile_survives_restart_history_export_and_deletion(saved_results):
    connect, data_rights = saved_results
    catalog = load_bundled_questionnaires()
    service, interaction = connect(catalog)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    await service.accept_terms(42, "en", now)
    form = catalog["ipip-ipc-32"]
    active = (await interaction.choose_mode(42, form.id, now)).replies[0]
    for number, item in enumerate(form.items, start=1):
        assert f"Question {number} of 32" in active.text
        assert active.buttons[0][0].text == "1 · Very inaccurate"
        assert active.buttons[4][0].text == "5 · Very accurate"
        assert all(
            len(encode_callback(b.intent).encode()) <= 64 for row in active.buttons for b in row
        )
        rating = 5 if item.trait.value == "LM" else 2
        intent = active.buttons[rating - 1][0].intent
        run, item_id, _ = intent.values
        active = (await interaction.answer(42, run, item_id, rating, now)).replies[0]
        if number == 17:
            service, interaction = connect(catalog)
            active = (await interaction.begin_or_resume(42, now)).replies[0]

    assert "Interpersonal style results" in active.text
    assert "Big Five" not in active.text and "Openness" not in active.text
    assert active.text.count(" / 5") == 8
    assert "<b>Showing warmth</b>  5.00 / 5" in active.text
    assert not any("facets" in b.text for row in active.buttons for b in row)
    _, reloaded = connect(catalog)
    assert (await reloaded.results(42)).replies[0].text == active.text
    examples = _button(active, "Everyday examples")
    assert encode_callback(examples) == f"re:{run}"
    detail = (await reloaded.view_result(42, run, examples=True)).replies[0]
    assert "offer reassurance" in detail.text
    assert "Big Five" not in detail.text
    assert _button(detail, "Back to summary").values == (run,)
    assert (
        "Showing warmth" not in (await reloaded.view_result(43, run, examples=True)).replies[0].text
    )

    other = await service.start(42, "mini-ipip-20", now + timedelta(days=1))
    for question in catalog["mini-ipip-20"].items:
        await service.answer(42, other.id, question.id, 3, now + timedelta(days=1))
    history = (await reloaded.history_page(42, 0)).replies[0]
    assert "Interpersonal Style" in history.text and "Quick Big Five" in history.text
    records = (await data_rights.export_user(42)).document["assessments"]
    exported = next(r for r in records if r["id"] == run)
    assert len(exported["scores"]) == 8 and exported["scores"]["LM"] == 5
    assert len(exported["answers"]) == 32 and not exported["facet_scores"]
    await reloaded.confirm_result_delete(42, run)
    remaining = (await data_rights.export_user(42)).document["assessments"]
    assert [r["id"] for r in remaining] == [other.id]
