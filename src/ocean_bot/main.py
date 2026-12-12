from __future__ import annotations

import argparse
import asyncio
import json
import logging
from collections.abc import Sequence
from dataclasses import asdict

from ocean_bot.config import Settings
from ocean_bot.log_redaction import install_log_redaction
from ocean_bot.runtime import Runtime


def _parse_command(argv: Sequence[str] | None) -> str:
    parser = argparse.ArgumentParser(description="Run the Telegram OCEAN bot")
    parser.add_argument(
        "command",
        nargs="?",
        default="serve",
        choices=("serve", "serve-webhook", "retention", "set-webhook", "check-webhook", "sync"),
    )
    return str(parser.parse_args(argv).command)


def run(argv: Sequence[str] | None = None) -> None:
    command = _parse_command(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    install_log_redaction()
    settings = Settings()  # type: ignore[call-arg]
    if (
        command in {"serve-webhook", "set-webhook", "check-webhook"}
        and not settings.webhook_enabled
    ):
        raise SystemExit(f"{command} requires OCEAN_WEBHOOK_BASE_URL and OCEAN_WEBHOOK_SECRET")
    runtime = Runtime(settings)
    if command == "retention":
        result = asyncio.run(runtime.run_retention())
        print(json.dumps(asdict(result), sort_keys=True))
        return
    if command == "set-webhook":
        asyncio.run(runtime.set_webhook())
        print("Webhook configured")
        return
    if command == "check-webhook":
        status = asyncio.run(runtime.check_webhook())
        print(json.dumps({**asdict(status), "ready": status.ready}, sort_keys=True))
        if not status.ready:
            raise SystemExit(1)
        return
    if command == "sync":
        sync_result = asyncio.run(runtime.run_sync())
        print(json.dumps(asdict(sync_result), sort_keys=True))
        return
    runtime.serve()
