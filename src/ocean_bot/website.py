"""Read-only web UI. The browser handles answers, scoring and storage."""

import argparse
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path

from aiohttp import web

from ocean_bot.application.presentation import (
    FACET_DESCRIPTIONS,
    GUIDES,
    MIDPOINT_RANGE,
    MODE_CHOICES,
    question_prompt,
    response_labels,
)
from ocean_bot.domain.catalog import load_bundled_questionnaires
from ocean_bot.domain.questionnaire import (
    INTERPERSONAL_ID,
    InterpersonalScale,
    Questionnaire,
    Trait,
)

_WEB = Path(__file__).parent / "web"


def public_catalog(questionnaires: Mapping[str, Questionnaire]) -> dict[str, object]:
    return {
        "traits": [{"id": trait, **asdict(GUIDES[trait])} for trait in Trait],
        "styles": [{"id": scale, **asdict(GUIDES[scale])} for scale in InterpersonalScale],
        "facetDescriptions": FACET_DESCRIPTIONS,
        "midpointRange": MIDPOINT_RANGE,
        "tests": [
            {
                **asdict(questionnaires[key]),
                "name": name,
                "profile": "interpersonal" if key == INTERPERSONAL_ID else "big-five",
                "prompt": question_prompt(key),
                "duration": duration,
                "description": description,
                "scale": response_labels(key),
            }
            for key, (name, duration, description) in MODE_CHOICES.items()
        ],
    }


def add_website(app: web.Application, questionnaires: Mapping[str, Questionnaire]) -> None:
    catalog = public_catalog(questionnaires)

    async def index(_: web.Request) -> web.FileResponse:
        return web.FileResponse(
            _WEB / "index.html",
            headers={
                "Content-Security-Policy": (
                    "default-src 'self'; base-uri 'none'; object-src 'none'; "
                    "frame-ancestors 'none'; form-action 'none'"
                ),
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def forms(_: web.Request) -> web.Response:
        return web.json_response(catalog)

    app.router.add_get("/", index)
    app.router.add_get("/questionnaires.json", forms)
    app.router.add_static("/assets", _WEB / "assets")


def standalone_app() -> web.Application:
    """Serve just the browser questionnaires while the Telegram service is offline."""
    app = web.Application()
    add_website(app, load_bundled_questionnaires())

    async def status(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "service": "website"})

    app.router.add_get("/health", status)
    app.router.add_get("/live", status)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve OCEAN without Telegram or a database")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    web.run_app(standalone_app(), host=args.host, port=args.port, access_log=None)


if __name__ == "__main__":
    main()
