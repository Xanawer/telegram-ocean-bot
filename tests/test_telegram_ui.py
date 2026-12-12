from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from ocean_bot.application.assessments import AssessmentService
from ocean_bot.application.interactions import AssessmentInteraction, TextFormat
from ocean_bot.domain.catalog import load_bundled_questionnaires
from ocean_bot.domain.questionnaire import Item, Questionnaire, Trait
from ocean_bot.infrastructure.memory import InMemoryAssessmentRepository
from ocean_bot.telegram.callbacks import encode_callback


def _interaction(questionnaire: Questionnaire) -> AssessmentInteraction:
    assessments = AssessmentService(
        InMemoryAssessmentRepository(), {questionnaire.id: questionnaire}
    )
    analytics = SimpleNamespace(record=AsyncMock())
    return AssessmentInteraction(
        assessments,
        analytics,  # type: ignore[arg-type]
        {questionnaire.id: questionnaire},
    )


async def test_question_outcome_has_progress_scale_and_bounded_callbacks() -> None:
    questionnaire = Questionnaire(
        "quick",
        "1",
        "Quick",
        (
            Item("e1", "I start conversations.", Trait.EXTRAVERSION, False),
            Item("e2", "I keep in the background.", Trait.EXTRAVERSION, True),
        ),
    )
    interaction = _interaction(questionnaire)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    await interaction.accept_consent(42, "en", now)

    outcome = await interaction.choose_mode(42, "quick", now)
    reply = outcome.replies[0]

    assert reply.text_format is TextFormat.HTML
    assert "<b>Question 1 of 2</b>" in reply.text
    assert "<code>█████░░░░░</code>" in reply.text
    assert "<b>I start conversations.</b>" in reply.text
    assert [row[0].text for row in reply.buttons[:-1]] == [
        "1 · Strongly disagree",
        "2 · Disagree",
        "3 · Neutral",
        "4 · Agree",
        "5 · Strongly agree",
    ]
    assert all(len(row) == 1 for row in reply.buttons[:-1])
    assert [button.text for button in reply.buttons[-1]] == ["Cancel"]
    assert all(len(encode_callback(row[0].intent).encode()) <= 64 for row in reply.buttons)

    second = await interaction.answer(
        42,
        reply.buttons[2][0].intent.values[0],
        reply.buttons[2][0].intent.values[1],
        3,
        now,
    )

    assert [button.text for button in second.replies[0].buttons[-1]] == ["← Back", "Cancel"]


async def test_completed_result_is_self_contained_and_non_clinical() -> None:
    questionnaire = Questionnaire(
        "quick",
        "1",
        "Quick",
        (Item("e1", "First", Trait.EXTRAVERSION, False, "Friendliness"),),
    )
    interaction = _interaction(questionnaire)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    await interaction.accept_consent(42, "en", now)
    started = await interaction.choose_mode(42, "quick", now)
    answer_intent = next(
        button.intent
        for row in started.replies[0].buttons
        for button in row
        if button.intent.action == "answer" and button.intent.values[-1] == "5"
    )

    completed = await interaction.answer(
        42,
        answer_intent.values[0],
        answer_intent.values[1],
        int(answer_intent.values[2]),
        now,
    )
    reply = completed.replies[0]
    text = reply.text

    assert reply.text_format is TextFormat.HTML
    assert "<b>Big Five results</b>" in text
    assert "Quick · 01 Jan 2026, 00:00:00 UTC" in text
    assert "<b>Extraversion</b>  5.00 / 5" in text
    assert "Friendliness" not in text
    facet_intent = next(
        button.intent
        for row in reply.buttons
        for button in row
        if button.intent.action == "result.facets"
    )
    facets = await interaction.view_result(42, *facet_intent.values)
    assert "• Friendliness: 5.00 / 5" in facets.replies[0].text
    assert "Population percentiles are not shown" in text
    assert "<b>Questions for reflection</b>" in text
    assert "self-reflection" in text
    assert "not a clinical assessment" in text.lower()


async def test_mode_picker_advertises_the_ipip_neo_120_suite() -> None:
    questionnaires = load_bundled_questionnaires()
    assessments = AssessmentService(InMemoryAssessmentRepository(), questionnaires)
    interaction = AssessmentInteraction(
        assessments,
        SimpleNamespace(record=AsyncMock()),  # type: ignore[arg-type]
        questionnaires,
    )
    now = datetime(2026, 1, 1, tzinfo=UTC)
    outcome = await interaction.accept_consent(42, "en", now)
    buttons = [button for row in outcome.replies[0].buttons for button in row]

    assert [button.intent.values for button in buttons] == [
        ("mini-ipip-20",),
        ("ipip-50",),
        ("ipip-120",),
        ("ipip-ipc-32",),
    ]
    assert [button.text for button in buttons] == [
        "Quick",
        "Detailed",
        "Facet profile",
        "Interpersonal style",
    ]
    assert "120 questions · 18-25 min" in outcome.replies[0].text

    started = await interaction.choose_mode(42, "ipip-120", now)
    assert started.replies[0].buttons[0][0].text == "1 · Very inaccurate"
    assert started.replies[0].buttons[-2][0].text == "5 · Very accurate"
