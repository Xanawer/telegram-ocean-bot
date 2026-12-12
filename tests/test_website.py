import json
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path
from random import Random

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from ocean_bot.application.presentation import (
    FACET_DESCRIPTIONS,
    GUIDES,
    MIDPOINT_RANGE,
    question_prompt,
    response_labels,
)
from ocean_bot.domain.catalog import load_bundled_questionnaires
from ocean_bot.domain.questionnaire import INTERPERSONAL_ID, InterpersonalScale, Trait
from ocean_bot.domain.scoring import score_questionnaire
from ocean_bot.website import add_website, standalone_app


async def test_website_can_run_without_bot_or_database_and_reports_its_scope() -> None:
    async with TestClient(TestServer(standalone_app())) as client:
        assert (await client.get("/")).status == 200
        assert len((await (await client.get("/questionnaires.json")).json())["tests"]) == 4
        for path in ("/live", "/health"):
            assert await (await client.get(path)).json() == {"status": "ok", "service": "website"}
        assert (await client.post("/telegram/webhook", json={})).status == 404


async def test_page_uses_only_read_only_public_questionnaire_data() -> None:
    questionnaires = load_bundled_questionnaires()
    app = web.Application()
    add_website(app, questionnaires)
    async with TestClient(TestServer(app)) as client:
        page = await client.get("/")
        assert page.content_type == "text/html"
        assert "Start the test" in await page.text()
        catalog = await (await client.get("/questionnaires.json")).json()
        assert [trait["id"] for trait in catalog["traits"]] == list(Trait)
        assert catalog["styles"] == [
            {"id": style, **asdict(GUIDES[style])} for style in InterpersonalScale
        ]
        assert catalog["midpointRange"] == list(MIDPOINT_RANGE)
        assert catalog["facetDescriptions"] == FACET_DESCRIPTIONS
        assert [test["id"] for test in catalog["tests"]] == list(questionnaires)
        for test in catalog["tests"]:
            questionnaire = questionnaires[test["id"]]
            expected = "interpersonal" if questionnaire.id == INTERPERSONAL_ID else "big-five"
            assert test["profile"] == expected
            assert test["prompt"] == question_prompt(questionnaire.id)
            assert test["version"] == questionnaire.version
            assert test["items"] == [asdict(item) for item in questionnaire.items]
            assert test["scale"] == list(response_labels(questionnaire.id))

        assert (await client.post("/questionnaires.json")).status == 405
        assert (await client.get("/assets/")).status == 403
        for asset in (
            "styles.css",
            "app.js",
            "assessment.mjs",
            "profile.mjs",
            "mark.svg",
            "coast.webp",
            "traits.webp",
            "dm-sans.woff2",
            "newsreader.woff2",
            "newsreader-italic.woff2",
        ):
            response = await client.get(f"/assets/{asset}")
            assert response.status == 200
            assert await response.read()


@pytest.mark.skipif(shutil.which("node") is None, reason="Needs Node to run browser scoring")
def test_browser_scores_match_python_for_all_instruments() -> None:
    rng = Random(1986)
    cases = []
    expected = []
    for test in load_bundled_questionnaires().values():
        for fixed in (1, 3, 5, None):
            answers = {item.id: fixed or rng.randint(1, 5) for item in test.items}
            result = score_questionnaire(test, answers)
            cases.append([asdict(test), list(answers.values())])
            expected.append(
                {"scores": dict(result.raw_scores), "facets": dict(result.facet_scores)}
            )

    completed = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            """
            import { readFileSync } from "node:fs";
            import { score } from "./assessment.mjs";
            const cases = JSON.parse(readFileSync(0, "utf8"));
            console.log(JSON.stringify(cases.map(([test, answers]) => score(test, answers))));
            """,
        ],
        cwd=Path(__file__).resolve().parents[1] / "src/ocean_bot/web/assets",
        input=json.dumps(cases),
        text=True,
        check=True,
        capture_output=True,
    )
    assert json.loads(completed.stdout) == expected


@pytest.mark.skipif(shutil.which("node") is None, reason="Needs Node to run browser helpers")
def test_browser_uses_the_same_examples_and_preserves_archived_records() -> None:
    ratings = [1, 2.49, 2.5, 3, 3.5, 3.51, 5]
    cases = [[asdict(guide), n] for guide in GUIDES.values() for n in ratings]
    completed = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            """
            import assert from "node:assert/strict";
            import { readFileSync } from "node:fs";
            import { exampleFor, readState, saveState, testFor } from "./assessment.mjs";
            const [cases, range] = JSON.parse(readFileSync(0, "utf8"));
            const tests = [{id: "ipip-50", version: "v2", items: [{}]}];
            const old = {id: "ipip-50", version: "v1", answers: [5, 3], updated: Date.now()};
            const current = {...old, version: "v2", answers: [4]};
            let saved = JSON.stringify({active: old, results: [old, current]});
            Object.defineProperty(globalThis, "localStorage", {value: {
                getItem: () => saved, setItem: (_, text) => { saved = text; },
            }});
            const state = readState(tests);
            assert.equal(testFor(tests, state.active), undefined);
            assert.deepEqual(state.results, [old, current]);
            state.results.pop();
            assert.ok(saveState(state));
            assert.deepEqual(readState(tests), {active: old, results: [old]});
            console.log(JSON.stringify(cases.map(([g, n]) => exampleFor(g, n, range))));
            """,
        ],
        cwd=Path(__file__).resolve().parents[1] / "src/ocean_bot/web/assets",
        input=json.dumps([cases, MIDPOINT_RANGE]),
        text=True,
        check=True,
        capture_output=True,
    )
    assert json.loads(completed.stdout) == [
        guide.example(n) for guide in GUIDES.values() for n in ratings
    ]
