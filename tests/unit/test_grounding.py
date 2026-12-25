"""Regression tests for claim verification. Several sentences come from real model output."""

import pytest

from backend.agents.verification import Fact, check_claim, unsupported_numbers
from backend.schemas.agents import Comparison


def comparison(key, topic, peer, value, peer_value, comparable=True):
    return Comparison(
        key=key,
        name=key,
        topic=topic,
        peer=peer,
        value=value,
        peer_value=peer_value,
        shown=str(value),
        peer_shown=str(peer_value),
        comparable=comparable,
        note="",
        source_ids=["s"],
    )


# the real 2026-12 figures: NVDA 54.9, MSFT 35.2, AMD 78.2
COMPARISONS = [
    comparison("volatility", "volatility", "MSFT", 54.9, 35.2),
    comparison("volatility", "volatility", "AMD", 54.9, 78.2),
    comparison("operating_margin", "profitability", "AMD", 60.4, 10.7),
    comparison("net_margin", "profitability", "AMD", 55.6, 12.5),
    comparison("revenue_growth", "growth", "MSFT", 65.5, 17.8, comparable=False),
]


def fact(topics, direction=0, quoted=False, text="fact"):
    return [Fact(text, ("s",), frozenset(topics), quoted, direction)]


def check(text, facts, quote=""):
    return check_claim(text, facts, quote, COMPARISONS)


@pytest.mark.parametrize(
    "text",
    [
        "NVDA's volatility is higher than AMD's.",
        "NVDA is more volatile than both MSFT and AMD.",
        "NVDA shows higher volatility compared with peers.",
        "NVDA is less volatile than MSFT.",
    ],
)
def test_incorrect_qualitative_comparisons(text):
    assert "unsupported comparison" in check(text, fact({"volatility"}))


@pytest.mark.parametrize(
    "text",
    [
        "NVDA is more volatile than MSFT.",
        "NVDA is less volatile than AMD but more volatile than MSFT.",
        "NVDA is more profitable than AMD.",
        "Higher volatility means larger price swings are possible.",
    ],
)
def test_comparisons_the_numbers_support(text):
    topic = "profitability" if "profit" in text else "volatility"
    assert check(text, fact({topic})) == ""


def test_comparison_needs_a_computed_comparable_basis():
    assert "no computed comparison" in check("Liquidity is stronger than AMD's.", fact({"liquidity"}))
    assert "not comparable" in check("Growth was higher than at MSFT.", fact({"growth"}))
    assert "with Intel" in check("NVDA is more volatile than Intel.", fact({"volatility"}))


@pytest.mark.parametrize(
    "text",
    [
        "MSFT is more volatile than NVDA.",  # false, and the numbers alone would have accepted it
        "AMD is less volatile than NVDA.",
        "MSFT is more volatile than the company.",
    ],
)
def test_reversed_subject_is_refused(text):
    assert "unsupported comparison" in check(text, fact({"volatility"}))


@pytest.mark.parametrize(
    "text, reason",
    [
        ("Customers are locked in by the software platform.", None),
        ("Debt leaves little room for a downturn.", "does not address: leverage"),
        ("Liquidity comfortably covers obligations.", "does not address: liquidity"),
    ],
)
def test_incorrect_citations(text, reason):
    result = check(text, fact({"revenue"}))
    assert result == "" if reason is None else reason in result


@pytest.mark.parametrize(
    "text, reason",
    [
        ("Revenue was $215.9 million.", "figure"),
        ("Margins improved to 71.1%.", "figure"),
        ("Margins will keep improving.", "forecast"),
        ("This may present a buying opportunity.", "advice"),
        ("Investors should watch margins.", "advice"),
        ("The shares look undervalued.", "advice"),
        ("It is the dominant supplier.", "superlative"),
    ],
)
def test_unsupported_claims(text, reason):
    assert reason in check(text, fact({"profitability", "revenue"}))
    assert check("Margins matter.", []) == "no evidence cited"


def test_direction_must_match_the_figures():
    fell, rose = fact({"profitability"}, -1), fact({"profitability"}, 1)
    assert "direction" in check("Margins expanded, showing pricing power.", fell)
    assert "direction" in check("Profitability deteriorated.", rose)
    assert check("Margins contracted, so each sale earns less.", fell) == ""
    assert check("Margins could expand if costs ease.", fell) == ""  # conditional, not a claim
    assert check("Margins expanded and contracted across lines.", fell + rose) == ""


def test_text_only_claims_need_a_verbatim_quote():
    source = fact(set(), quoted=True, text="The company sells warehouse robots to logistics firms.")
    claim = "The business serves logistics customers."
    assert check(claim, source, "sells warehouse robots to logistics firms") == ""
    assert "quote" in check(claim, source, "sells drones to farmers across the world")
    assert "quote" in check(claim, source, "")


@pytest.mark.parametrize(
    "text",
    [
        "Revenue was $215.9 million.",
        "Revenue was $215.9.",
        "Revenue was $220 billion.",
        "Revenue grew 215.9%.",
    ],
)
def test_unit_mismatches_against_quoted_text(text):
    quote = "Revenue was $215,938 million for the year."
    assert unsupported_numbers(text, quote)
    assert unsupported_numbers("Revenue was $215.9 billion.", quote) == []


def test_values_that_display_the_same_are_not_ranked():
    close = Comparison(
        key="debt_to_equity",
        name="d",
        topic="leverage",
        peer="AMD",
        value=0.054,
        peer_value=0.051,
        shown="0.05",
        peer_shown="0.05",
        comparable=True,
        note="",
        source_ids=["s"],
    )
    for text in ("NVDA has more leverage than AMD.", "NVDA has less debt than AMD."):
        assert "unsupported comparison" in check_claim(text, fact({"leverage"}), "", [close])
