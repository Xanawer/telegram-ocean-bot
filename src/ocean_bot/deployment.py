"""Read-only release checks. Never receive updates, publish commands or log remote bodies."""

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand
from aiohttp import ClientError, ClientSession, ClientTimeout

from ocean_bot.domain.catalog import load_bundled_questionnaires
from ocean_bot.website import public_catalog

WEBHOOK_PATH = "/telegram/webhook"
UPDATE_TYPES = ("message", "callback_query")
COMMANDS = (
    BotCommand(command="test", description="Start or resume a personality test"),
    BotCommand(command="results", description="Show your latest result"),
    BotCommand(command="export", description="Download your stored data"),
    BotCommand(command="delete_me", description="Delete your stored data"),
    BotCommand(command="privacy", description="Read the privacy notice"),
    BotCommand(command="help", description="Show available commands"),
)


@dataclass(slots=True)
class WebhookStatus:
    site: bool = False
    website_only: bool = False
    live: bool = False
    health: bool = False
    catalog_matches: bool = False
    webhook_matches: bool = False
    commands_match: bool = False
    accepts_messages_and_buttons: bool = False
    pending_updates: int | None = None
    recent_delivery_error: bool | None = None

    @property
    def ready(self) -> bool:
        return (
            self.site
            and not self.website_only
            and self.live
            and self.health
            and self.catalog_matches
            and self.webhook_matches
            and self.commands_match
            and self.accepts_messages_and_buttons
            and self.pending_updates == 0
            and self.recent_delivery_error is False
        )


async def _get(client: ClientSession, url: str) -> object:
    try:
        async with client.get(url, allow_redirects=False) as response:
            if response.status == 200:
                if response.content_type == "text/html":
                    return "/assets/app.js" in await response.text()
                return await response.json()
    except (ClientError, TimeoutError, ValueError):
        pass
    return None


async def inspect_webhook(bot: Bot, base_url: str) -> WebhookStatus:
    """Compare public endpoints and Telegram metadata to this build at a quiet time."""
    async with ClientSession(timeout=ClientTimeout(total=10)) as client:
        page, live, health, catalog = await asyncio.gather(
            *(
                _get(client, base_url + path)
                for path in ("/", "/live", "/health", "/questionnaires.json")
            )
        )
    expected = public_catalog(load_bundled_questionnaires())
    website_status = {"status": "ok", "service": "website"}
    status = WebhookStatus(
        site=page is True,
        website_only=live == website_status or health == website_status,
        live=live in ({"status": "ok"}, website_status),
        health=health in ({"status": "ok"}, website_status),
        catalog_matches=catalog == json.loads(json.dumps(expected)),
    )
    try:
        info = await bot.get_webhook_info(request_timeout=10)
        status.webhook_matches = info.url == base_url + WEBHOOK_PATH
        status.pending_updates = info.pending_update_count
        status.accepts_messages_and_buttons = not info.allowed_updates or set(
            UPDATE_TYPES
        ).issubset(info.allowed_updates)
        status.recent_delivery_error = (
            info.last_error_date is not None
            and info.last_error_date >= datetime.now(UTC) - timedelta(minutes=10)
        )
        # aiogram binds API response objects to a bot. Model equality includes
        # that private context, while Telegram's menu only has these two fields.
        menu = await bot.get_my_commands(request_timeout=10)
        status.commands_match = [(c.command, c.description) for c in menu] == [
            (c.command, c.description) for c in COMMANDS
        ]
    except (TelegramAPIError, ClientError, TimeoutError):
        # Leave unavailable checks unset. Telegram error text may contain private details.
        pass
    return status
