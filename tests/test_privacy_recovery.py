import json
from datetime import UTC, datetime, timedelta
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Update
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from ocean_bot.config import Settings
from ocean_bot.infrastructure.database import Base
from ocean_bot.runtime import Runtime
from ocean_bot.telegram import handlers


@pytest.fixture
async def bot(tmp_path, monkeypatch):
    delivery = SimpleNamespace(call=AsyncMock())
    monkeypatch.setattr(handlers, "_message_delivery", delivery)
    monkeypatch.setattr(handlers, "_callback_delivery", SimpleNamespace(call=AsyncMock()))
    modules = Runtime(
        Settings(
            _env_file=None,
            bot_token="123456:test-token",
            database_url=f"sqlite+aiosqlite:///{tmp_path / 'bot.db'}",
            analytics_pepper="test-analytics-pepper",
            admin_user_id=99,
            privacy_contact="privacy@example.test",
            storage_mode="remote",
        ),
    )._application_modules()
    async with modules.database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    try:
        yield modules, delivery.call
    finally:
        await modules.close()


async def _update(bot, text, *, callback=False, user_id=42):
    modules, delivery = bot
    delivery.reset_mock()
    user = {"id": user_id, "is_bot": False, "first_name": "Tester"}
    message = {
        "message_id": 1,
        "date": 0,
        "chat": {"id": user_id, "type": "private"},
        "from": user,
        "text": text,
    }
    payload = (
        {
            "callback_query": {
                "id": "1",
                "from": user,
                "chat_instance": "1",
                "data": text,
                "message": message,
            }
        }
        if callback
        else {"message": message}
    )
    await modules.dispatcher.feed_update(
        modules.bot, Update.model_validate({"update_id": 1, **payload})
    )
    return [call.args[0] for call in delivery.await_args_list]


async def _complete(assessments, now):
    run = await assessments.start(42, "mini-ipip-20", now)
    for _ in range(run.total_items):
        item = run.current_item_id
        transition = await assessments.answer(42, run.id, item, 3, now)
        run = transition.view
    return run.id


async def test_delete_only_a_cancelled_test_even_if_a_new_one_has_started(bot) -> None:
    modules, _ = bot
    service = modules.database.assessments
    now = datetime.now(UTC)
    await service.accept_terms(42, "en", now)
    completed = await _complete(service, now)
    active = await service.start(42, "ipip-ipc-32", now)
    await service.answer(42, active.id, active.current_item_id, 4, now)

    async def tap(data, user_id=42):
        [reply] = await _update(bot, data, callback=True, user_id=user_id)
        markup = reply.keywords.get("reply_markup")
        buttons = {
            b.text: b.callback_data
            for row in (markup.inline_keyboard if markup else [])
            for b in row
        }
        assert all(len(code.encode()) <= 64 for code in buttons.values())
        return reply.args[0], buttons

    _, choices = await tap(f"c:{active.id}")
    text, cancelled = await tap(choices["End assessment"])
    assert "1 saved answer" in text
    question, confirm = await tap(cancelled["Delete this cancelled test"])
    assert "Interpersonal Style" in question and "Permanently" in question
    assert (await tap(confirm["Keep"]))[1] == cancelled
    assert (await service.get(42, active.id)).answered_count == 1
    _, confirm = await tap(cancelled["Delete this cancelled test"])
    erase = confirm["Delete test"]
    assert "out of date" in (await tap(erase, user_id=43))[0]
    assert (await service.get(42, active.id)).answered_count == 1

    newer = await service.start(42, "ipip-50", now)
    for other in (completed, newer.id):
        assert "out of date" in (await tap(erase.replace(active.id, other)))[0]
    assert "answers deleted" in (await tap(erase))[0]
    assert "out of date" in (await tap(erase))[0]
    [document] = await _update(bot, "/export")
    assert {row["id"] for row in json.loads(document.args[0].data)["assessments"]} == {
        completed,
        newer.id,
    }
    assert (await service.resume(42, now)).id == newer.id


async def test_declining_a_stale_prompt_leaves_saved_data_available(bot) -> None:
    modules, _ = bot
    await _update(bot, "/start")
    await _update(bot, "/start")
    await _update(bot, "consent:accept", callback=True)
    now = datetime.now(UTC)
    run = await modules.database.assessments.start(42, "mini-ipip-20", now)
    item = run.current_item_id
    await modules.database.assessments.answer(42, run.id, item, 4, now)

    [reply] = await _update(bot, "consent:decline", callback=True)
    assert "declined this prompt" in reply.args[0].lower()
    assert "/privacy" in reply.args[0]
    assert "/delete_me" in reply.args[0]
    [export] = await _update(bot, "/export")
    document = json.loads(export.args[0].data)
    assert document["user"]["telegram_user_id"] == 42
    assert document["assessments"][0]["answers"] == {item: 4}

    await modules.database.retention.run(now + timedelta(days=31))
    [after_expiry] = await _update(bot, "/export")
    expired = json.loads(after_expiry.args[0].data)["assessments"][0]
    assert expired["status"] == "expired"
    assert expired["answers"] == {item: 4}

    [confirmation] = await _update(bot, "/delete_me")
    assert "linkable analytics" in confirmation.args[0]
    [deletion] = await _update(bot, "delete:confirm", callback=True)
    assert "exports remain" in deletion.args[0]
    [after_deletion] = await _update(bot, "/export")
    assert json.loads(after_deletion.args[0].data) == {
        "user": None,
        "assessments": [],
        "analytics": [],
    }


async def test_failed_storage_reads_offer_retry_then_deliver_saved_data(bot) -> None:
    modules, _ = bot
    now = datetime.now(UTC)
    assessments = modules.database.assessments
    await assessments.accept_terms(42, "en", now)
    first = await _complete(assessments, now)
    second = await _complete(assessments, now + timedelta(minutes=1))

    await modules.database.analytics.record(42, "assessment_completed", now)
    engine = modules.database.engine.sync_engine

    def fail_select(connection, cursor, statement, params, context, executemany, *, table):
        if f"FROM {table} " in statement:
            raise OperationalError(statement, params, RuntimeError("sensitive-detail"))

    for text, callback, command, table in (
        ("/export", False, "/export", "analytics_events"),
        ("/results", False, "/results", "assessments"),
        ("history:page:0", True, "/results", "assessments"),
        (f"result:view:{first}", True, "/results", "assessments"),
        (f"re:{first}", True, "/results", "assessments"),
        (f"rf:{first}:openness", True, "/results", "assessments"),
        (f"result:delete:{second}", True, "/results", "assessments"),
        (f"result:confirm:{second}", True, "/results", "assessments"),
    ):
        listener = partial(fail_select, table=table)
        event.listen(engine, "before_cursor_execute", listener)
        try:
            [reply] = await _update(bot, text, callback=callback)
            assert reply.func.__name__ in {"answer", "reply"}
            assert command in reply.args[0]
            assert "try" in reply.args[0].lower()
            assert "sensitive-detail" not in reply.args[0]
        finally:
            event.remove(engine, "before_cursor_execute", listener)

    [export] = await _update(bot, "/export")
    document = json.loads(export.args[0].data)
    assert {run["id"] for run in document["assessments"]} == {first, second}
    assert all(len(run["answers"]) == 20 for run in document["assessments"])
    assert [record["name"] for record in document["analytics"]] == ["assessment_completed"]
    [latest] = await _update(bot, "/results")
    assert "Big Five results" in latest.args[0]
    [history] = await _update(bot, "history:page:0", callback=True)
    assert history.func.__name__ == "edit_text"
    assert "Saved results" in history.args[0]


async def test_committed_result_deletion_reports_success_when_list_refresh_fails(bot):
    modules, _ = bot
    now = datetime.now(UTC)
    service = modules.database.assessments
    await service.accept_terms(42, "en", now)
    result_id = await _complete(service, now)
    engine = modules.database.engine.sync_engine

    def fail_history(connection, cursor, statement, params, context, executemany):
        if "ORDER BY assessments.completed_at" in statement:
            raise OperationalError(statement, params, RuntimeError("offline"))

    event.listen(engine, "before_cursor_execute", fail_history)
    try:
        [reply] = await _update(bot, f"result:confirm:{result_id}", callback=True)
        assert "Result deleted" in reply.args[0] and "/results" in reply.args[0]
    finally:
        event.remove(engine, "before_cursor_execute", fail_history)
    [export] = await _update(bot, "/export")
    assert json.loads(export.args[0].data)["assessments"] == []


@pytest.mark.parametrize(
    ("mode", "storage"),
    [
        ("remote", "configured database"),
        ("shadow", "mirrors data to local SQLite"),
        ("authoritative", "synchronizes to the configured database"),
    ],
)
async def test_privacy_notice_matches_configured_storage(mode, storage, tmp_path, monkeypatch):
    delivery = SimpleNamespace(call=AsyncMock())
    monkeypatch.setattr(handlers, "_message_delivery", delivery)
    modules = Runtime(
        Settings(
            _env_file=None,
            bot_token="123456:test-token",
            database_url=f"sqlite+aiosqlite:///{tmp_path / 'bot.db'}",
            analytics_pepper="test-analytics-pepper",
            admin_user_id=99,
            privacy_contact="privacy@example.test",
            storage_mode=mode,
            local_database_url=f"sqlite+aiosqlite:///{tmp_path / 'local.db'}",
        ),
    )._application_modules()
    try:
        [reply] = await _update((modules, delivery.call), "/privacy")
    finally:
        await modules.close()
    notice = reply.args[0]
    assert storage in notice
    assert "Railway" not in notice and "Supabase" not in notice
    assert "30 days of inactivity" in notice
    assert "Answers remain stored" in notice
    assert "/results" in notice and "/delete_me" in notice
    assert "privacy@example.test" in notice


async def test_privacy_notice_uses_the_public_provider_description(bot) -> None:
    modules, _ = bot
    location = "Railway hosts this bot in Amsterdam, Netherlands."
    modules.dispatcher["data_location"] = location
    [reply] = await _update(bot, "/privacy")
    assert location in reply.args[0]
    assert "privacy@example.test" in reply.args[0]
    assert "sqlite+" not in reply.args[0]
    assert "test-token" not in reply.args[0]
