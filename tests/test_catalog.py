import hashlib
from collections import Counter
from pathlib import Path

import pytest

from ocean_bot.domain.catalog import load_bundled_questionnaires
from ocean_bot.domain.questionnaire import INTERPERSONAL_ID, InterpersonalScale, Trait
from ocean_bot.domain.scoring import score_questionnaire


def test_bundled_questionnaires_match_published_item_counts_and_keys() -> None:
    catalog = load_bundled_questionnaires()
    quick = catalog["mini-ipip-20"]
    detailed = catalog["ipip-50"]
    facet = catalog["ipip-120"]

    assert len(quick.items) == 20
    assert Counter(item.trait for item in quick.items) == {trait: 4 for trait in Trait}
    assert quick.items[0].text == "Am the life of the party."
    assert quick.items[5].reverse is True
    assert quick.items[8].trait is Trait.NEUROTICISM
    assert quick.items[8].reverse is True

    assert len(detailed.items) == 50
    assert Counter(item.trait for item in detailed.items) == {trait: 10 for trait in Trait}
    assert detailed.items[3].text == "Get stressed out easily."
    assert detailed.items[3].trait is Trait.NEUROTICISM
    assert detailed.items[3].reverse is False
    assert detailed.items[8].text == "Am relaxed most of the time."
    assert detailed.items[8].reverse is True

    assert len(facet.items) == 120
    assert Counter(item.trait for item in facet.items) == {trait: 24 for trait in Trait}
    assert set(Counter(item.facet for item in facet.items).values()) == {4}
    assert len({item.facet for item in facet.items}) == 30
    assert facet.items[0].text == "Worry about things."
    assert facet.items[0].facet == "Anxiety"
    assert facet.items[8].text == "Use others for my own ends."
    assert facet.items[8].reverse is True
    assert facet.items[115].text == "Remain calm under pressure."
    assert facet.items[115].trait is Trait.NEUROTICISM
    assert facet.items[115].reverse is True


@pytest.mark.parametrize(
    ("filename", "expected_sha256"),
    [
        (
            "mini_ipip_20.json",
            "71b279fd45a70dd398dc65f37d54bfcd3012f7ecb1d8c2396c544234d9958d88",
        ),
        (
            "ipip_50.json",
            "2eb6bc85e59d991fa3703856210fb0214c15f98276eb50948de387d0969215e1",
        ),
        (
            "ipip_ipc_32.json",
            "81d8ad98dd60e15d69680eae6f215d462efbd0bca5aafc16ba3d6cb0f537a606",
        ),
        (
            "ipip_120.json",
            "a38df4704595c05f6ae19e32e92e8fbec4a2168312cc7e029b55ad9241d07552",
        ),
    ],
)
def test_instrument_wording_order_and_keys_match_verified_snapshots(
    filename: str,
    expected_sha256: str,
) -> None:
    path = Path(__file__).parents[1] / "src" / "ocean_bot" / "data" / filename
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha256


def test_all_published_keys_produce_fixed_worked_scores() -> None:
    catalog = load_bundled_questionnaires()
    expected = {
        INTERPERSONAL_ID: {scale: 5.0 for scale in InterpersonalScale},
        "mini-ipip-20": {
            Trait.EXTRAVERSION: 3.0,
            Trait.AGREEABLENESS: 3.0,
            Trait.CONSCIENTIOUSNESS: 3.0,
            Trait.NEUROTICISM: 3.0,
            Trait.OPENNESS: 2.0,
        },
        "ipip-50": {
            Trait.EXTRAVERSION: 3.0,
            Trait.AGREEABLENESS: 3.4,
            Trait.CONSCIENTIOUSNESS: 3.4,
            Trait.NEUROTICISM: 4.2,
            Trait.OPENNESS: 3.8,
        },
        "ipip-120": {
            Trait.NEUROTICISM: 3.8333333333333335,
            Trait.EXTRAVERSION: 4.0,
            Trait.OPENNESS: 3.0,
            Trait.AGREEABLENESS: 2.1666666666666665,
            Trait.CONSCIENTIOUSNESS: 2.8333333333333335,
        },
    }
    for questionnaire_id, questionnaire in catalog.items():
        answers = {item.id: 5 for item in questionnaire.items}
        assert score_questionnaire(questionnaire, answers).raw_scores == expected[questionnaire_id]


def test_interpersonal_survey_order_and_published_octant_keys() -> None:
    survey = load_bundled_questionnaires()[INTERPERSONAL_ID]
    assert len(survey.items) == 32
    assert all(not item.reverse and item.facet is None for item in survey.items)
    # Independent of the JSON grouping, transcribed from the IPIP-IPC scoring key.
    expected = {
        "PA": [6, 14, 22, 30],
        "BC": [7, 15, 23, 31],
        "DE": [8, 16, 24, 32],
        "FG": [1, 9, 17, 25],
        "HI": [2, 10, 18, 26],
        "JK": [3, 11, 19, 27],
        "LM": [4, 12, 20, 28],
        "NO": [5, 13, 21, 29],
    }
    assert {
        scale.value: [i for i, item in enumerate(survey.items, 1) if item.trait is scale]
        for scale in InterpersonalScale
    } == expected
    responses = [
        4,
        3,
        3,
        5,
        4,
        2,
        1,
        2,
        4,
        3,
        2,
        4,
        5,
        3,
        2,
        2,
        5,
        3,
        4,
        5,
        3,
        2,
        2,
        2,
        4,
        2,
        4,
        5,
        4,
        4,
        1,
        3,
    ]
    result = score_questionnaire(
        survey, {item.id: rating for item, rating in zip(survey.items, responses, strict=True)}
    )
    assert result.raw_scores == {
        "PA": 2.75,
        "BC": 1.5,
        "DE": 2.25,
        "FG": 4.25,
        "HI": 2.75,
        "JK": 3.25,
        "LM": 4.75,
        "NO": 4.0,
    }
    assert not result.facet_scores
