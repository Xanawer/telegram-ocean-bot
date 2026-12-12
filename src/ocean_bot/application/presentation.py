"""Questionnaire copy and score explanations shared by Telegram and the website."""

from dataclasses import dataclass

from ocean_bot.domain.questionnaire import INTERPERSONAL_ID, InterpersonalScale, Scale, Trait

MODE_CHOICES = {
    "mini-ipip-20": ("Quick", "3-5 min", "A first look at your five traits."),
    "ipip-50": ("Detailed", "8-12 min", "Ten questions per trait for a fuller picture."),
    "ipip-120": (
        "Facet profile",
        "18-25 min",
        "Explore 30 facets. Includes questions about mood and voting.",
    ),
    INTERPERSONAL_ID: (
        "Interpersonal style",
        "5-8 min",
        "Explore eight ways you interact with people, from speaking up to offering support.",
    ),
}


def response_labels(questionnaire_id: str) -> tuple[str, ...]:
    if questionnaire_id in ("ipip-120", INTERPERSONAL_ID):
        return (
            "Very inaccurate",
            "Moderately inaccurate",
            "Neither accurate nor inaccurate",
            "Moderately accurate",
            "Very accurate",
        )
    return ("Strongly disagree", "Disagree", "Neutral", "Agree", "Strongly agree")


def question_prompt(questionnaire_id: str) -> str:
    if questionnaire_id in ("ipip-120", INTERPERSONAL_ID):
        return "How accurately does this describe you as you usually are?"
    return "Thinking about how you usually act, how much do you agree?"


# These cut points only choose an everyday illustration around the rating midpoint.
# They are not population norms, classifications, or part of the scoring key.
MIDPOINT_RANGE = (2.5, 3.5)


@dataclass(frozen=True, slots=True)
class ScaleGuide:
    name: str
    lower: str
    middle: str
    upper: str
    prompt: str

    def example(self, score: float) -> str:
        low, high = MIDPOINT_RANGE
        if score < low:
            return self.lower
        if score > high:
            return self.upper
        return self.middle


GUIDES: dict[Scale, ScaleGuide] = {
    Trait.OPENNESS: ScaleGuide(
        "Openness",
        "You might like to start with a concrete example when learning something new.",
        "You might explore a new idea by connecting it to something familiar.",
        "You may enjoy playing with ideas and imagining how things could be different.",
        "When did a new idea last change your plans?",
    ),
    Trait.CONSCIENTIOUSNESS: ScaleGuide(
        "Conscientiousness",
        "You may prefer to work out the details as you go.",
        "You might plan important deadlines and leave room to improvise day to day.",
        "You may find it natural to make a plan and work through it step by step.",
        "Which routine makes your day easier, and where do you like to improvise?",
    ),
    Trait.EXTRAVERSION: ScaleGuide(
        "Extraversion",
        "You may enjoy quieter settings or a conversation with one person at a time.",
        "You might enjoy a lively gathering and want some quiet time afterwards.",
        "You may find it easy to start conversations and join a busy group.",
        "Which social settings leave you feeling most energised?",
    ),
    Trait.AGREEABLENESS: ScaleGuide(
        "Agreeableness",
        "You might speak up about a disagreement even when others want to move on.",
        "You may weigh other people’s needs alongside your own priorities.",
        "You may notice when someone needs support and look for common ground.",
        "How do you decide when to compromise and when to hold a boundary?",
    ),
    Trait.NEUROTICISM: ScaleGuide(
        "Neuroticism",
        "You may stay fairly steady when plans change unexpectedly.",
        "Some setbacks may pass quickly while others stay with you longer.",
        "You may feel worry or frustration quite strongly when something goes wrong.",
        "What helps you settle after a stressful moment?",
    ),
    InterpersonalScale.ASSURED_DOMINANT: ScaleGuide(
        "Taking the floor",
        "You might let someone else draw the group’s attention.",
        "You may step into the spotlight for some topics and step back for others.",
        "You may be comfortable holding the group’s attention while you speak.",
        "What makes you want to take the lead in a discussion?",
    ),
    InterpersonalScale.GREGARIOUS_EXTRAVERTED: ScaleGuide(
        "Seeking company",
        "You might wait for someone to approach you at a gathering.",
        "You may enjoy meeting people once you find a shared interest.",
        "You may enjoy meeting new people and starting conversations.",
        "Where does starting a conversation feel easiest?",
    ),
    InterpersonalScale.WARM_AGREEABLE: ScaleGuide(
        "Showing warmth",
        "You may leave space for someone to ask before offering reassurance.",
        "You might check in more readily with people you know well.",
        "You may be quick to ask how someone is doing and offer reassurance.",
        "How do you show someone that you’re listening?",
    ),
    InterpersonalScale.UNASSUMING_INGENUOUS: ScaleGuide(
        "Putting others first",
        "You may make your own preferences clear when a group is deciding.",
        "You might accommodate a small request but want a say in bigger decisions.",
        "You may readily make room for other people’s needs or preferences.",
        "When do you find it easy to say what you need?",
    ),
    InterpersonalScale.UNASSURED_SUBMISSIVE: ScaleGuide(
        "Yielding the floor",
        "You may be comfortable drawing attention to what you’ve done.",
        "You might speak up at times and let others take the lead at others.",
        "You may prefer to let people finish and keep the spotlight off yourself.",
        "When would you like to have a little more time to speak?",
    ),
    InterpersonalScale.ALOOF_INTROVERTED: ScaleGuide(
        "Staying private",
        "You may be comfortable sharing your thoughts around people you’ve just met.",
        "How much you share might depend on how familiar the group feels.",
        "You may take time to open up around people you don’t know well.",
        "What helps you feel ready to share something personal?",
    ),
    InterpersonalScale.COLD_HEARTED: ScaleGuide(
        "Keeping distance",
        "You may find yourself getting involved in other people’s difficulties.",
        "You might weigh how much help to offer when someone faces a problem.",
        "You may expect people to handle difficulties on their own.",
        "What helps you decide when to offer support and when to give space?",
    ),
    InterpersonalScale.ARROGANT_CALCULATING: ScaleGuide(
        "Challenging others",
        "You may take care to soften your words when you disagree.",
        "You might challenge a point directly in some settings and more gently in others.",
        "You may be quick to contradict someone or speak sharply when frustrated.",
        "How do people respond when you challenge an idea?",
    ),
}

# Plain-language glosses accompany the original facet names, including on old results.
FACET_DESCRIPTIONS = {
    "Anxiety": "How readily worries come to mind",
    "Anger": "How easily frustration flares up",
    "Depression": "How often you describe feeling down. This score cannot diagnose depression.",
    "Self-Consciousness": "How comfortable you feel when people are watching",
    "Immoderation": "How hard it feels to resist a temptation",
    "Vulnerability": "How overwhelming pressure can feel",
    "Friendliness": "How readily you warm to people",
    "Gregariousness": "How much you enjoy being in a crowd",
    "Assertiveness": "How readily you speak up or lead",
    "Activity Level": "How busy you like to keep your day",
    "Excitement Seeking": "How much you enjoy a thrill",
    "Cheerfulness": "How often you express positive feelings",
    "Imagination": "How often you picture possibilities",
    "Artistic Interests": "How much art and beauty engage you",
    "Emotionality": "How closely you notice and experience feelings",
    "Adventurousness": "How much you enjoy trying unfamiliar things",
    "Intellect": "Interest in ideas and abstract problems. This score does not measure IQ.",
    "Liberalism": "Views on conventions and politics. Local context can affect these answers.",
    "Trust": "How readily you expect good intentions",
    "Morality": "How directly you deal with others. This score cannot judge your character.",
    "Altruism": "How readily you offer help",
    "Cooperation": "How you respond to conflict",
    "Modesty": "How much you play down your achievements",
    "Sympathy": "How strongly others’ difficulties move you",
    "Self-Efficacy": "How confident you feel about getting things done",
    "Orderliness": "How much you like things organised",
    "Dutifulness": "How closely you keep commitments",
    "Achievement Striving": "How much effort you put into reaching a goal",
    "Self-Discipline": "How readily you begin and stick with a task",
    "Cautiousness": "How much you think things through before acting",
}
