import json
from dataclasses import asdict
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot
from aiogram.types import BotCommand, WebhookInfo
from aiohttp import web
from aiohttp.test_utils import TestServer

from ocean_bot import main
from ocean_bot.config import Settings
from ocean_bot.deployment import COMMANDS, WEBHOOK_PATH, WebhookStatus, inspect_webhook
from ocean_bot.runtime import Runtime
from ocean_bot.website import standalone_app


def settings(**kwargs: object) -> Settings:
    return Settings(
        _env_file=None,
        bot_token="123456:example-token",
        database_url="sqlite+aiosqlite://",
        analytics_pepper="local-example-pepper",
        admin_user_id=42,
        privacy_contact="test@example.com",
        retention_mode="external",
        webhook_setup_mode="external",
        webhook_secret="s" * 32,
        **kwargs,
    )


def test_webhook_only_start_cannot_fall_back_to_polling(monkeypatch):
    monkeypatch.setattr(main, "Settings", lambda: settings(webhook_base_url="  "))
    monkeypatch.setattr(Runtime, "serve", lambda _: pytest.fail("must not start polling"))
    with pytest.raises(SystemExit, match="OCEAN_WEBHOOK_BASE_URL"):
        main.run(["serve-webhook"])


async def test_check_matches_website_and_telegram_without_subscription_changes() -> None:
    cfg = settings(webhook_base_url="https://bot.example.com")
    async with TestServer(Runtime(cfg).webhook_app()) as server:
        base = str(server.make_url("/")).rstrip("/")
        bot = SimpleNamespace(
            get_webhook_info=AsyncMock(
                return_value=WebhookInfo(
                    url=base + WEBHOOK_PATH,
                    has_custom_certificate=False,
                    allowed_updates=["callback_query", "message"],
                    pending_update_count=0,
                )
            ),
            get_my_commands=AsyncMock(return_value=list(COMMANDS)),
        )
        status = await inspect_webhook(bot, base)
        assert status.ready, status
        bot.get_webhook_info.assert_awaited_once()
        bot.get_my_commands.assert_awaited_once()

        bot.get_webhook_info.return_value = WebhookInfo(
            url="https://old.example.com/hidden",
            has_custom_certificate=False,
            last_error_date=datetime.now(UTC),
            last_error_message="sensitive details",
            pending_update_count=8,
            allowed_updates=["message"],
        )
        bot.get_my_commands.return_value = list(COMMANDS[:-1])
        stale = await inspect_webhook(bot, base)
        assert not stale.ready and not stale.commands_match and not stale.webhook_matches
        assert not stale.accepts_messages_and_buttons and stale.recent_delivery_error
        assert stale.pending_updates == 8 and stale.site and stale.catalog_matches
        assert "hidden" not in str(stale) and "sensitive" not in str(stale)


async def test_menu_ignores_bot_context_but_checks_order_and_descriptions() -> None:
    cfg = settings(webhook_base_url="https://bot.example.com")
    async with (
        TestServer(Runtime(cfg).webhook_app()) as server,
        Bot(cfg.bot_token.get_secret_value()) as client,
    ):
        base = str(server.make_url("/")).rstrip("/")
        menu = [
            BotCommand.model_validate(c.model_dump(), context={"bot": client}) for c in COMMANDS
        ]
        assert all(c.bot is client for c in menu)
        bot = SimpleNamespace(
            get_webhook_info=AsyncMock(
                return_value=WebhookInfo(
                    url=base + WEBHOOK_PATH,
                    has_custom_certificate=False,
                    allowed_updates=["message", "callback_query"],
                    pending_update_count=0,
                )
            ),
            get_my_commands=AsyncMock(return_value=menu),
        )
        assert (await inspect_webhook(bot, base)).ready
        bot.get_my_commands.return_value = menu[::-1]
        assert not (await inspect_webhook(bot, base)).commands_match
        bot.get_my_commands.return_value = [
            menu[0].model_copy(update={"description": "Old instructions"}),
            *menu[1:],
        ]
        assert not (await inspect_webhook(bot, base)).commands_match


async def test_healthy_website_alone_does_not_signal_telegram_readiness() -> None:
    async with TestServer(standalone_app()) as server:
        base = str(server.make_url("/")).rstrip("/")
        bot = SimpleNamespace(
            get_webhook_info=AsyncMock(
                return_value=WebhookInfo(
                    url=base + WEBHOOK_PATH, has_custom_certificate=False, pending_update_count=0
                )
            ),
            get_my_commands=AsyncMock(return_value=list(COMMANDS)),
        )
        status = await inspect_webhook(bot, base)
    assert status.site and status.live and status.health and status.catalog_matches
    assert status.website_only and not status.ready


async def test_check_rejects_redirects_old_catalog_and_degraded_health() -> None:
    async def respond(request: web.Request) -> web.Response:
        if request.path == "/":
            raise web.HTTPFound("/new")
        if request.path == "/new":
            return web.Response(text="/assets/app.js", content_type="text/html")
        if request.path == "/live":
            return web.json_response({"status": "ok"})
        if request.path == "/health":
            return web.json_response({"status": "degraded"})
        return web.json_response({"tests": []})

    app = web.Application()
    app.router.add_get("/{path:.*}", respond)
    async with TestServer(app) as server:
        bot = SimpleNamespace(get_webhook_info=AsyncMock(side_effect=TimeoutError))
        result = await inspect_webhook(bot, str(server.make_url("/")).rstrip("/"))
    assert result.live and not result.health
    assert not result.site and not result.catalog_matches
    assert result.pending_updates is None and not result.ready


async def test_check_closes_telegram_session_and_normalizes_base_url(monkeypatch) -> None:
    cfg = settings(webhook_base_url="https://example.com/prefix/")
    bot = SimpleNamespace(session=SimpleNamespace(close=AsyncMock()))
    expected = WebhookStatus()
    probe = AsyncMock(return_value=expected)
    monkeypatch.setattr("ocean_bot.runtime.inspect_webhook", probe)
    result = await Runtime(cfg, bot_factory=lambda _: bot).check_webhook()
    assert result is expected
    probe.assert_awaited_once_with(bot, "https://example.com/prefix")
    bot.session.close.assert_awaited_once()


def test_failure_status_has_nonzero_exit_and_no_private_details(monkeypatch, capsys) -> None:
    cfg = settings(webhook_base_url="https://example.com")
    monkeypatch.setattr(main, "Settings", lambda: cfg)
    status = WebhookStatus(pending_updates=3)
    monkeypatch.setattr(Runtime, "check_webhook", AsyncMock(return_value=status))
    with pytest.raises(SystemExit) as stopped:
        main.run(["check-webhook"])
    assert stopped.value.code == 1
    assert json.loads(capsys.readouterr().out) == {**asdict(status), "ready": False}
