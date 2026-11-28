from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from html import escape

from ocean_bot.application.analytics import AnalyticsEvent, AnalyticsService
from ocean_bot.application.assessments import (
    ActiveAssessmentExists,
    AssessmentEventFactory,
    AssessmentExpired,
    AssessmentNotFound,
    AssessmentService,
    ConsentRequired,
    StaleInput,
    StorageUnavailable,
    SyncBacklogExceeded,
)
from ocean_bot.domain.assessment import Assessment, AssessmentStatus, AssessmentView
from ocean_bot.domain.questionnaire import Questionnaire, Trait

_logger = logging.getLogger(__name__)


class Delivery(StrEnum):
    SEND = "send"
    EDIT = "edit"
    REPLY = "reply"


class TextFormat(StrEnum):
    PLAIN = "plain"
    HTML = "html"


@dataclass(frozen=True, slots=True)
class CallbackIntent:
    action: str
    values: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class InteractionButton:
    text: str
    intent: CallbackIntent


@dataclass(frozen=True, slots=True)
class InteractionReply:
    text: str
    buttons: tuple[tuple[InteractionButton, ...], ...] = ()
    delivery: Delivery = Delivery.SEND
    text_format: TextFormat = TextFormat.PLAIN


@dataclass(frozen=True, slots=True)
class InteractionOutcome:
    replies: tuple[InteractionReply, ...] = ()
    callback_notice: str | None = None
    callback_alert: bool = False


PRIVACY_SUMMARY = (
    "Big Five self-reflection for people aged 13 or older.\n\n"
    "The bot temporarily stores active responses on Railway and synchronizes your Telegram "
    "ID, answers, results, timestamps, and navigation events to Supabase. Required analytics "
    "support operation and product improvement. "
    "Use /privacy for retention and provider details. Results are not clinical advice."
)

_TRAIT_LABELS = {
    Trait.OPENNESS: "Openness",
    Trait.CONSCIENTIOUSNESS: "Conscientiousness",
    Trait.EXTRAVERSION: "Extraversion",
    Trait.AGREEABLENESS: "Agreeableness",
    Trait.NEUROTICISM: "Neuroticism",
}
_MODE_CHOICES = {
    "mini-ipip-20": ("Quick", "3-5 min", "Recommended for a first look at the five traits."),
    "ipip-50": ("Detailed", "8-12 min", "More questions about the same five traits."),
    "ipip-120": ("Facet profile", "18-25 min", "Includes six facets for each trait."),
}

_REFLECTIONS = {
    Trait.OPENNESS: "How much do you seek new ideas and experiences?",
    Trait.CONSCIENTIOUSNESS: "How do structure and follow-through show up in your routines?",
    Trait.EXTRAVERSION: "Which social settings tend to give you energy?",
    Trait.AGREEABLENESS: "How do you balance cooperation with your own boundaries?",
    Trait.NEUROTICISM: "What situations tend to intensify or settle your emotions?",
}


def _progress_bar(current: int, total: int, width: int = 10) -> str:
    partial_blocks = ("", "▏", "▎", "▍", "▌", "▋", "▊", "▉")
    units = min(width * 8, max(0, round(current / total * width * 8)))
    full_blocks, partial_units = divmod(units, 8)
    partial = partial_blocks[partial_units]
    empty_blocks = width - full_blocks - bool(partial)
    return "█" * full_blocks + partial + "░" * empty_blocks


class AssessmentInteraction:
    def __init__(
        self,
        assessments: AssessmentService,
        analytics: AnalyticsService,
        questionnaires: Mapping[str, Questionnaire],
        transition_analytics_persisted: bool = False,
    ) -> None:
        self._assessments = assessments
        self._analytics = analytics
        self._questionnaires = dict(questionnaires)
        self._transition_analytics_persisted = transition_analytics_persisted

    async def start(self, telegram_user_id: int) -> InteractionOutcome:
        if await self._assessments.has_consent(telegram_user_id):
            return self._send("Welcome back. Use /test to start or resume an assessment.")
        return InteractionOutcome((self._privacy_reply(),))

    async def accept_consent(
        self,
        telegram_user_id: int,
        language_code: str | None,
        now: datetime,
    ) -> InteractionOutcome:
        try:
            await self._assessments.accept_terms(telegram_user_id, language_code, now)
        except StorageUnavailable as error:
            return self._alert(str(error))
        await self._record(telegram_user_id, "consent_accepted", now)
        return InteractionOutcome(
            (self._mode_reply(Delivery.EDIT),),
            callback_notice="Privacy notice accepted",
        )

    def decline_consent(self) -> InteractionOutcome:
        return self._edit("No data was stored. Send /start if you decide to use the bot later.")

    async def begin_or_resume(
        self, telegram_user_id: int, now: datetime, delivery: Delivery = Delivery.SEND
    ) -> InteractionOutcome:
        if not await self._assessments.has_consent(telegram_user_id):
            return InteractionOutcome((replace(self._privacy_reply(), delivery=delivery),))
        active = await self._assessments.resume(telegram_user_id, now)
        if active is None:
            reply = self._mode_reply(delivery)
            if await self._assessments.latest_assessment_expired(telegram_user_id):
                reply = replace(
                    reply,
                    text=(
                        "Your previous assessment expired after 30 days without activity. "
                        "You can start a new assessment.\n\n" + reply.text
                    ),
                )
            return InteractionOutcome((reply,))
        await self._record(telegram_user_id, "assessment_resumed", now)
        return InteractionOutcome((self._question_reply(active, delivery),))

    async def choose_mode(
        self,
        telegram_user_id: int,
        questionnaire_id: str,
        now: datetime,
    ) -> InteractionOutcome:
        event_name = "assessment_started"
        try:
            assessment = await self._assessments.start(telegram_user_id, questionnaire_id, now)
        except ActiveAssessmentExists:
            resumed = await self._assessments.resume(telegram_user_id, now)
            if resumed is None:
                return await self.begin_or_resume(telegram_user_id, now, Delivery.EDIT)
            assessment = resumed
            event_name = "assessment_resumed"
        except (
            ConsentRequired,
            AssessmentNotFound,
            StorageUnavailable,
            SyncBacklogExceeded,
        ) as error:
            return self._alert(str(error))
        await self._record(
            telegram_user_id,
            event_name,
            now,
            {"questionnaire_id": assessment.questionnaire_id},
        )
        reply = self._question_reply(assessment, Delivery.EDIT)
        if assessment.questionnaire_id != questionnaire_id:
            title = self._questionnaires[assessment.questionnaire_id].title
            reply = replace(reply, text=f"Resuming your {escape(title)}.\n\n{reply.text}")
        return InteractionOutcome((reply,))

    async def answer(
        self,
        telegram_user_id: int,
        assessment_id: str,
        item_id: str,
        value: int,
        now: datetime,
    ) -> InteractionOutcome:
        event_factory: AssessmentEventFactory | None = None
        if self._transition_analytics_persisted:
            event_factory = self._transition_event_factory(
                now,
                "answer_recorded",
                "assessment_completed",
            )
        try:
            transition = await self._assessments.answer(
                telegram_user_id,
                assessment_id,
                item_id,
                value,
                now,
                event_factory,
            )
        except (AssessmentNotFound, StaleInput) as error:
            return self._assessment_recovery(error)
        except (ValueError, StorageUnavailable) as error:
            return self._alert(str(error))
        assessment = transition.view
        if transition.changed and not self._transition_analytics_persisted:
            event_name = (
                "assessment_completed"
                if assessment.status is AssessmentStatus.COMPLETED
                else "answer_recorded"
            )
            await self._record(
                telegram_user_id,
                event_name,
                now,
                {"questionnaire_id": assessment.questionnaire_id},
            )
        reply = (
            self._result_reply(assessment, Delivery.EDIT)
            if assessment.status is AssessmentStatus.COMPLETED
            else self._question_reply(assessment, Delivery.EDIT)
        )
        return InteractionOutcome((reply,))

    async def back(
        self,
        telegram_user_id: int,
        assessment_id: str,
        now: datetime,
        expected_answered: int | None = None,
    ) -> InteractionOutcome:
        event_factory: AssessmentEventFactory | None = None
        if self._transition_analytics_persisted:
            event_factory = self._transition_event_factory(now, "back_used")
        try:
            transition = await self._assessments.back(
                telegram_user_id,
                assessment_id,
                now,
                event_factory,
                expected_answered,
            )
        except (AssessmentNotFound, StaleInput) as error:
            return self._assessment_recovery(error)
        except StorageUnavailable as error:
            return self._alert(str(error))
        if transition.changed and not self._transition_analytics_persisted:
            await self._record(
                telegram_user_id,
                "back_used",
                now,
                {"questionnaire_id": transition.view.questionnaire_id},
            )
        return InteractionOutcome((self._question_reply(transition.view, Delivery.EDIT),))

    async def cancel(
        self, telegram_user_id: int, assessment_id: str, now: datetime
    ) -> InteractionOutcome:
        try:
            prompt = await self._assessments.request_cancel(telegram_user_id, assessment_id, now)
        except (AssessmentNotFound, StaleInput) as error:
            return self._assessment_recovery(error)
        except StorageUnavailable as error:
            return self._alert(str(error))
        answer_label = "answer" if prompt.answered_count == 1 else "answers"
        return InteractionOutcome(
            (
                InteractionReply(
                    f"You have {prompt.answered_count} saved {answer_label}. "
                    "You can close the chat and use /test to resume within 30 days "
                    "of your last activity. Ending this assessment means you can't resume it.",
                    (
                        (InteractionButton("Keep answering", CallbackIntent("assessment.resume")),),
                        (
                            InteractionButton(
                                "End assessment",
                                CallbackIntent("cancel.confirm", (assessment_id, prompt.revision)),
                            ),
                        ),
                    ),
                    Delivery.EDIT,
                ),
            )
        )

    async def confirm_cancel(
        self, telegram_user_id: int, assessment_id: str, revision: str, now: datetime
    ) -> InteractionOutcome:
        event_factory: AssessmentEventFactory | None = None
        if self._transition_analytics_persisted:
            event_factory = self._transition_event_factory(
                now,
                "assessment_cancelled",
            )
        try:
            transition = await self._assessments.cancel(
                telegram_user_id,
                assessment_id,
                now,
                event_factory,
                expected_revision=revision,
            )
        except (AssessmentNotFound, StaleInput) as error:
            return self._assessment_recovery(error)
        except StorageUnavailable as error:
            return self._alert(str(error))
        if not self._transition_analytics_persisted:
            await self._record(
                telegram_user_id,
                "assessment_cancelled",
                now,
                {"questionnaire_id": transition.view.questionnaire_id},
            )
        return self._edit("Assessment cancelled. Use /test to start again.")

    def _assessment_recovery(self, error: AssessmentNotFound | StaleInput) -> InteractionOutcome:
        text = (
            "This assessment expired after 30 days without activity."
            if isinstance(error, AssessmentExpired)
            else "This assessment button is out of date."
        )
        return InteractionOutcome(
            (
                InteractionReply(
                    text,
                    ((InteractionButton("Open /test", CallbackIntent("assessment.resume")),),),
                    Delivery.EDIT,
                ),
            )
        )

    async def results(self, telegram_user_id: int) -> InteractionOutcome:
        history = await self._assessments.history(telegram_user_id)
        if not history:
            return self._send("No completed assessments yet. Use /test to begin.")
        return InteractionOutcome((self._result_reply(history[0]),))

    async def history_page(self, telegram_user_id: int, page: int) -> InteractionOutcome:
        history = await self._assessments.history(telegram_user_id)
        return InteractionOutcome((self._history_reply(history, page),))

    async def view_result(
        self, telegram_user_id: int, assessment_id: str, facet_group: str | None = None
    ) -> InteractionOutcome:
        try:
            result = await self._saved_result(telegram_user_id, assessment_id)
        except AssessmentNotFound:
            return await self.history_page(telegram_user_id, 0)
        except StorageUnavailable as error:
            return self._alert(str(error))
        if facet_group is None:
            reply = self._result_reply(result, Delivery.EDIT)
        else:
            facets = self._facet_groups(result).get(facet_group)
            if facets is None:
                return self._alert("These facet scores are unavailable.")
            reply = self._facet_reply(result, facet_group, facets)
        return InteractionOutcome((reply,))

    async def request_result_delete(
        self, telegram_user_id: int, assessment_id: str
    ) -> InteractionOutcome:
        try:
            result = await self._saved_result(telegram_user_id, assessment_id)
        except AssessmentNotFound:
            return await self.history_page(telegram_user_id, 0)
        except StorageUnavailable as error:
            return self._alert(str(error))
        buttons = (
            (
                InteractionButton("Keep", CallbackIntent("result.view", (assessment_id,))),
                InteractionButton(
                    "Delete result", CallbackIntent("result.confirm", (assessment_id,))
                ),
            ),
        )
        return InteractionOutcome(
            (
                InteractionReply(
                    f"<b>Delete this saved result?</b>\n\n{self._result_identity(result)}"
                    "\n\nThis permanently deletes the stored result and its answers. "
                    "Earlier Telegram messages and downloaded exports stay with you.",
                    buttons,
                    Delivery.EDIT,
                    TextFormat.HTML,
                ),
            )
        )

    async def confirm_result_delete(
        self, telegram_user_id: int, assessment_id: str
    ) -> InteractionOutcome:
        try:
            await self._assessments.delete_assessment(telegram_user_id, assessment_id)
        except AssessmentNotFound:
            return await self.history_page(telegram_user_id, 0)
        except (StaleInput, StorageUnavailable) as error:
            return self._alert(str(error))
        try:
            history = await self._assessments.history(telegram_user_id)
        except StorageUnavailable:
            return self._edit("Result deleted. Use /results to refresh saved results.")
        reply = self._history_reply(history, 0, notice="Result deleted.")
        return InteractionOutcome((reply,))

    def keep_result(self) -> InteractionOutcome:
        return self._edit("Result kept. Use /results to see your saved results.")

    async def _saved_result(self, telegram_user_id: int, assessment_id: str) -> AssessmentView:
        result = await self._assessments.get(telegram_user_id, assessment_id)
        if result.status is not AssessmentStatus.COMPLETED:
            raise AssessmentNotFound("Result is unavailable")
        return result

    def _privacy_reply(self) -> InteractionReply:
        buttons = (
            (
                InteractionButton("I am 13+ and accept", CallbackIntent("consent.accept")),
                InteractionButton("Decline", CallbackIntent("consent.decline")),
            ),
        )
        return InteractionReply(PRIVACY_SUMMARY, buttons)

    def _mode_reply(self, delivery: Delivery = Delivery.SEND) -> InteractionReply:
        rows: list[tuple[InteractionButton, ...]] = []
        descriptions = ["Choose an assessment"]
        for questionnaire_id, (label, duration, detail) in _MODE_CHOICES.items():
            questionnaire = self._questionnaires.get(questionnaire_id)
            if questionnaire is None:
                continue
            count = len(questionnaire.items)
            descriptions.append(f"{label} · {count} questions · {duration}\n{detail}")
            rows.append((InteractionButton(label, CallbackIntent("mode", (questionnaire.id,))),))
        return InteractionReply("\n\n".join(descriptions), tuple(rows), delivery)

    def _question_reply(
        self,
        assessment: AssessmentView,
        delivery: Delivery = Delivery.SEND,
    ) -> InteractionReply:
        questionnaire = self._questionnaires[assessment.questionnaire_id]
        if assessment.status is not AssessmentStatus.ACTIVE or assessment.current_item_id is None:
            raise ValueError("Only an active assessment can render a question")
        item = next(item for item in questionnaire.items if item.id == assessment.current_item_id)
        progress = assessment.answered_count + 1
        scale_labels = (
            (
                "Very inaccurate",
                "Moderately inaccurate",
                "Neither accurate nor inaccurate",
                "Moderately accurate",
                "Very accurate",
            )
            if questionnaire.id == "ipip-120"
            else (
                "Strongly disagree",
                "Disagree",
                "Neutral",
                "Agree",
                "Strongly agree",
            )
        )
        text = (
            f"<b>Question {progress} of {assessment.total_items}</b>\n"
            f"<code>{_progress_bar(progress, assessment.total_items)}</code>\n\n"
            f"<b>{escape(item.text)}</b>"
        )
        answers = tuple(
            (
                InteractionButton(
                    f"{value} · {label}",
                    CallbackIntent("answer", (assessment.id, item.id, str(value))),
                ),
            )
            for value, label in enumerate(scale_labels, start=1)
        )
        navigation: list[InteractionButton] = []
        if assessment.answered_count:
            navigation.append(
                InteractionButton(
                    "← Back",
                    CallbackIntent("back", (assessment.id, str(assessment.answered_count))),
                )
            )
        navigation.append(InteractionButton("Cancel", CallbackIntent("cancel", (assessment.id,))))
        return InteractionReply(
            text,
            (*answers, tuple(navigation)),
            delivery,
            TextFormat.HTML,
        )

    def _result_reply(
        self, assessment: AssessmentView, delivery: Delivery = Delivery.SEND
    ) -> InteractionReply:
        score_lines = [
            f"<b>{_TRAIT_LABELS[trait]}</b>  {assessment.scores[trait]:.2f} / 5"
            for trait in Trait
            if trait in assessment.scores
        ]
        prompts = [_REFLECTIONS[trait] for trait in Trait if trait in assessment.scores][:2]
        text = "\n".join(
            [
                "<b>Big Five results</b>",
                self._result_identity(assessment),
                "",
                *score_lines,
                "",
                "Each score averages your scored answers for that trait on a 1–5 scale. "
                "Higher scores suggest more of that trait. Population percentiles are not shown.",
                "",
                "<b>Questions for reflection</b>",
                *(f"• {prompt}" for prompt in prompts),
                "",
                "<i>For self-reflection only. This is not a clinical assessment.</i>",
            ]
        )
        facet_buttons = tuple(
            (
                InteractionButton(
                    f"{_TRAIT_LABELS[Trait(group)]} facets" if group != "other" else "Saved facets",
                    CallbackIntent("result.facets", (assessment.id, group)),
                ),
            )
            for group in self._facet_groups(assessment)
        )
        buttons = (
            *facet_buttons,
            (InteractionButton("Saved results", CallbackIntent("history.page", ("0",))),),
            (
                InteractionButton(
                    "Delete this result", CallbackIntent("result.delete", (assessment.id,))
                ),
            ),
        )
        return InteractionReply(text, buttons, delivery, TextFormat.HTML)

    def _facet_groups(self, assessment: AssessmentView) -> dict[str, dict[str, float]]:
        remaining = dict(assessment.facet_scores)
        groups: dict[str, dict[str, float]] = {}
        questionnaire = self._matching_questionnaire(assessment)
        if questionnaire is not None:
            for item in questionnaire.items:
                if item.facet is not None and item.facet in remaining:
                    groups.setdefault(item.trait.value, {})[item.facet] = remaining.pop(item.facet)
        if remaining:
            groups["other"] = remaining
        return groups

    def _facet_reply(
        self, assessment: AssessmentView, group: str, facets: Mapping[str, float]
    ) -> InteractionReply:
        label = "Saved facets" if group == "other" else f"{_TRAIT_LABELS[Trait(group)]} facets"
        text = "\n".join(
            [
                f"<b>{label}</b>",
                self._result_identity(assessment),
                "",
                *(f"• {escape(name)}: {score:.2f} / 5" for name, score in facets.items()),
            ]
        )
        buttons = (
            (
                InteractionButton(
                    "Back to summary", CallbackIntent("result.view", (assessment.id,))
                ),
            ),
        )
        return InteractionReply(text, buttons, Delivery.EDIT, TextFormat.HTML)

    def _matching_questionnaire(self, assessment: AssessmentView) -> Questionnaire | None:
        questionnaire = self._questionnaires.get(assessment.questionnaire_id)
        if questionnaire is not None and questionnaire.version == assessment.questionnaire_version:
            return questionnaire
        return None

    def _result_identity(self, assessment: AssessmentView) -> str:
        questionnaire = self._matching_questionnaire(assessment)
        title = (
            questionnaire.title
            if questionnaire is not None
            else f"{assessment.questionnaire_id} ({assessment.questionnaire_version})"
        )
        completed = (
            assessment.completed_at.astimezone(UTC).strftime("%d %b %Y, %H:%M:%S UTC")
            if assessment.completed_at is not None
            else "Completion time unavailable"
        )
        return f"{escape(title)} · {completed}\n<code>{escape(assessment.id)}</code>"

    def _history_reply(
        self, history: list[AssessmentView], page: int, notice: str | None = None
    ) -> InteractionReply:
        heading = f"{notice}\n\n<b>Saved results</b>" if notice else "<b>Saved results</b>"
        if not history:
            return InteractionReply(
                f"{heading}\nNo completed assessments yet. Use /test to begin.",
                delivery=Delivery.EDIT,
                text_format=TextFormat.HTML,
            )
        page_size = 5
        page_count = (len(history) + page_size - 1) // page_size
        page = min(max(page, 0), page_count - 1)
        first = page * page_size
        visible = list(enumerate(history[first : first + page_size], start=first + 1))
        text = "\n\n".join(
            [
                f"{heading} · Page {page + 1} of {page_count}",
                *(f"<b>{index}.</b> {self._result_identity(view)}" for index, view in visible),
            ]
        )
        rows: list[tuple[InteractionButton, ...]] = [
            (InteractionButton(f"View result {index}", CallbackIntent("result.view", (view.id,))),)
            for index, view in visible
        ]
        navigation: list[InteractionButton] = []
        if page > 0:
            navigation.append(
                InteractionButton("Previous", CallbackIntent("history.page", (str(page - 1),)))
            )
        if page + 1 < page_count:
            navigation.append(
                InteractionButton("Next", CallbackIntent("history.page", (str(page + 1),)))
            )
        if navigation:
            rows.append(tuple(navigation))
        return InteractionReply(text, tuple(rows), Delivery.EDIT, TextFormat.HTML)

    async def _record(
        self,
        telegram_user_id: int,
        name: str,
        occurred_at: datetime,
        properties: Mapping[str, str] | None = None,
    ) -> None:
        try:
            await self._analytics.record(telegram_user_id, name, occurred_at, properties)
        except Exception:
            _logger.exception("Analytics recording failed", extra={"event_name": name})

    @staticmethod
    def _transition_event_factory(
        occurred_at: datetime,
        name: str,
        completed_name: str | None = None,
    ) -> AssessmentEventFactory:
        def event_for(assessment: Assessment) -> AnalyticsEvent:
            event_name = (
                completed_name
                if completed_name is not None and assessment.status is AssessmentStatus.COMPLETED
                else name
            )
            return AnalyticsEvent(
                event_name,
                occurred_at,
                {"questionnaire_id": assessment.questionnaire_id},
            )

        return event_for

    @staticmethod
    def _send(text: str) -> InteractionOutcome:
        return InteractionOutcome((InteractionReply(text),))

    @staticmethod
    def _edit(text: str) -> InteractionOutcome:
        return InteractionOutcome((InteractionReply(text, delivery=Delivery.EDIT),))

    @staticmethod
    def _alert(text: str) -> InteractionOutcome:
        return InteractionOutcome(callback_notice=text, callback_alert=True)
