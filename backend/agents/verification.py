"""Deterministic checks for model-written interpretation.

The model never states figures or decides which value is larger: code supplies facts and computed
comparisons, and a claim is rejected unless its cited facts cover it and do not contradict it.
These checks catch specific errors; they do not prove a sentence true.
"""

import re
from dataclasses import dataclass

from backend.calculations.financial_metrics import SCALES
from backend.schemas.agents import Comparison

NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.\-/])([-−]?)\s?(?:US)?\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?"
    r"\s?(%|percent\b|trillion\b|billion\b|million\b|thousand\b|bn\b|x\b)?(?![\d\-/]|[A-Za-z])"
)
# Phrases whose digits are names or time spans, not measurements
NOT_DATA = re.compile(
    r"\b(?:10-[KQ]|8-K|20-F|FY\s?\d{2,4}|Q[1-4]|S&P\s?500|\d{4}-\d{2}-\d{2}|"
    r"(?:\d+[- ](?:day|week|month|year|quarter)s?)|(?:signal\s?\(\d+\))|"
    r"(?:RSI|MACD|SMA)\s?\(?\d+(?:/\d+)*\)?|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2},? \d{4})(?!\w)",
    re.IGNORECASE,
)
ADVICE = re.compile(
    r"\b(?:strong\s+(?:buy|sell)|(?:buy|sell|hold)\s+(?:the\s+|this\s+)?(?:stock|shares|rating)|"
    r"(?:you|investors?)\s+(?:should|must|ought|may want|might want|need to)|we\s+recommend|"
    r"price target|recommend(?:s|ed)?\s+(?:buying|selling|holding)|(?:buying|selling)\s+opportunity|"
    r"(?:attractive|good)\s+(?:entry|investment|time to (?:buy|sell))|under-?valued|over-?valued|"
    r"investment potential)\b",
    re.IGNORECASE,
)
FORECAST = re.compile(
    r"\b(?:will|shall|is (?:expected|likely|set|poised|bound) to|are (?:expected|likely|set|poised) to|"
    r"going to|we expect|forecasts?|predicts?)\b",
    re.IGNORECASE,
)
SUPERLATIVE = re.compile(
    r"\b(?:market[- ]leader|industry[- ]leading|leading|dominant|dominance|best[- ]in[- ]class|"
    r"superior|unmatched|unrivall?ed|strongest|weakest|highest|lowest|best|worst)\b",
    re.IGNORECASE,
)

# topic -> words in a claim that are about it
TOPICS = {
    "growth": r"\bgrowth\b|\bgrow(?:s|ing|n)?\b|\bgrew\b",
    "revenue": r"\brevenues?\b|\bsales\b|\btop[- ]line\b",
    "profitability": r"\bmargins?\b|\bprofit\w*|\bearnings\b|\bnet income\b|\breturn on\b",
    "cash_flow": r"\bcash flows?\b|\bfree cash\b|\bcash generation\b",
    "liquidity": r"\bliquid\w*|\bcurrent ratio\b|\bshort[- ]term obligations\b",
    "leverage": r"\bdebt\b|\bleverage\w*|\bborrowing\w*|\bcapital structure\b",
    "valuation": r"\bvaluation\b|\bprice[- ]to[- ]\w+|\bP/E\b|\bmultiples?\b",
    "volatility": r"\bvolatil\w*|\bprice swings?\b",
    "momentum": r"\bmomentum\b|\bRSI\b|\bMACD\b|\bmoving averages?\b|\btechnical\w*",
    "price": r"\bshare price\b|\bstock price\b|\bprice returns?\b|\bdrawdown\b|\bshares\b",
}
COMPARATOR = re.compile(
    r"\bthan\b|\bcompared\b|\brelative to\b|\bversus\b|\bvs\.?\b|\boutperform\w*|\bunderperform\w*|"
    r"\bpeers?\b|\bcompetitors?\b|\brivals?\b|\bindustry\b",
    re.IGNORECASE,
)
# a proper name right after "than" / "compared with" is the other side of the comparison
OTHER_PARTY = re.compile(
    r"\b(?:[Tt]han|[Cc]ompared (?:with|to)|[Rr]elative to|[Vv]ersus|vs\.?)\s+(?:(?:both|its|the)\s+)?"
    r"([A-Z][A-Za-z&]+)"
)
GENERIC = {"Peers", "Competitors", "Rivals", "The", "Its", "Both", "Industry"}
MORE = re.compile(
    r"\b(?:higher|greater|larger|more|stronger|better|above|exceed\w*|outperform\w*|outpac\w*|ahead)\b",
    re.IGNORECASE,
)
LESS = re.compile(
    r"\b(?:lower|smaller|less|weaker|worse|below|trail\w*|underperform\w*|lag\w*|behind|fewer)\b",
    re.IGNORECASE,
)
UP = re.compile(
    r"\b(?:improv\w*|expand\w*|expansion|rose|ris(?:e|es|ing|en)|grew|grow(?:s|ing|n)?|increas\w*|"
    r"strengthen\w*|recover\w*|gain(?:s|ed|ing)?)\b",
    re.IGNORECASE,
)
DOWN = re.compile(
    r"\b(?:contract(?:ed|ing|ion|s)?|declin\w*|fell|fall(?:s|ing|en)?|decreas\w*|weaken\w*|"
    r"deteriorat\w*|drop\w*|shr[au]nk\w*|compress\w*)\b",
    re.IGNORECASE,
)
CONDITIONAL = re.compile(r"\b(?:if|could|may|might|would|whether|unless)\b", re.IGNORECASE)
CLAUSE = re.compile(r"[.;](?!\d)|\b(?:but|while|whereas|although|though)\b", re.IGNORECASE)


def topics_in(text: str) -> set[str]:
    return {topic for topic, pattern in TOPICS.items() if re.search(pattern, text, re.IGNORECASE)}


@dataclass(frozen=True)
class Fact:
    """Something code retrieved or calculated, which a claim may cite."""

    text: str
    source_ids: tuple[str, ...]
    topics: frozenset[str] = frozenset()
    quoted: bool = False  # free text from a filing or news item
    direction: int = 0  # +1 rose, -1 fell, for facts about change


def numbers_in(text: str):
    """Yield (value in base units, half-unit tolerance, is_percent, raw)."""
    text = NOT_DATA.sub(" ", text)
    for match in NUMBER.finditer(text):
        sign, whole, decimals, suffix = match.groups()
        suffix = (suffix or "").lower()
        raw = match.group(0).strip()
        value = float(whole.replace(",", "") + (decimals or ""))
        plain = not suffix and not decimals and "$" not in raw
        if plain and (1900 <= value <= 2100 or value <= 4):
            continue  # a year, or "two of 3 segments"
        scale = {
            "trillion": "trillion",
            "billion": "billion",
            "bn": "billion",
            "million": "million",
            "thousand": "thousand",
        }.get(suffix, "")
        step = 10 ** -len(decimals[1:]) if decimals else 1.0
        factor = SCALES[scale]
        value, tolerance = value * factor, step / 2 * factor
        yield (-value if sign else value), tolerance * 1.0001, suffix in ("%", "percent"), raw


def unsupported_numbers(text: str, evidence: str) -> list[str]:
    """Figures in `text` that do not appear, with the same unit and scale, in `evidence`."""
    known = [(abs(v), pct) for v, _, pct, _ in numbers_in(evidence)]
    return [
        raw
        for value, tolerance, pct, raw in numbers_in(text)
        if not any(p == pct and abs(v - abs(value)) <= tolerance for v, p in known)
    ]


def _comparison_problem(clause: str, context: set[str], comparisons: list[Comparison]) -> str:
    """Accept only "<the analysed company> is more/less X than <measured peer>" that the numbers show."""
    peers = {c.peer for c in comparisons}
    named = {p for p in peers if re.search(rf"\b{re.escape(p)}\b", clause)}
    if not named and not COMPARATOR.search(clause):
        return ""  # e.g. "higher volatility means larger swings": no other party involved
    more, less = MORE.search(clause), LESS.search(clause)
    if not more and not less:
        return ""
    if strangers := {name for name in OTHER_PARTY.findall(clause) if name not in peers | GENERIC}:
        return f"unsupported comparison: no computed comparison with {', '.join(sorted(strangers))}"
    word = min(m.start() for m in (more, less) if m)
    if any(re.search(rf"\b{re.escape(p)}\b", clause[:word]) for p in named):
        return "unsupported comparison: the analysed company must be the subject"
    topics = topics_in(clause) or context
    if "growth" in topics:
        topics = {"growth"}
    relevant = [c for c in comparisons if c.topic in topics and (not named or c.peer in named)]
    if not relevant or (named and {c.peer for c in relevant} != named):
        return "unsupported comparison: no computed comparison for it"
    if any(not c.comparable for c in relevant):
        return "unsupported comparison: periods are not comparable"
    holds = [  # values that display identically support neither "more" nor "less"
        c.shown != c.peer_shown and (c.value > c.peer_value if more else c.value < c.peer_value)
        for c in relevant
    ]
    if (more and less) or not all(holds):
        return "unsupported comparison: computed values do not show it"
    return ""


def check_claim(
    text: str, facts: list[Fact], quote: str = "", comparisons: list[Comparison] | None = None
) -> str:
    """Return why this interpretation must be rejected, or ""."""
    if not facts:
        return "no evidence cited"
    if ADVICE.search(text):
        return "reads as investment advice"
    if FORECAST.search(text):
        return "states a forecast"
    if list(numbers_in(text)):
        return "states a figure (figures are shown from the cited facts only)"
    quoted = " ".join(f.text for f in facts if f.quoted)
    if all(f.quoted for f in facts):
        wanted = " ".join(quote.lower().split())
        if len(wanted) < 20 or wanted not in " ".join(quoted.lower().split()):
            return "quote not found in the cited text"
    if word := SUPERLATIVE.search(text):
        if word.group(0).lower() not in quoted.lower():
            return f"unsupported superlative: {word.group(0)}"
    covered = set().union(*(f.topics for f in facts))
    if missing := topics_in(text) - covered:
        return f"cited evidence does not address: {', '.join(sorted(missing))}"

    context = topics_in(text)
    for clause in CLAUSE.split(text):
        if problem := _comparison_problem(clause, context, comparisons or []):
            return problem
        if CONDITIONAL.search(clause) or COMPARATOR.search(clause):
            continue
        claimed = bool(UP.search(clause)) - bool(DOWN.search(clause))
        topics = topics_in(clause) - {"growth"}
        known = [f.direction for f in facts if f.direction and f.topics & topics]
        if claimed and known and all(d == -claimed for d in known):
            return "direction contradicts the cited figures"
    return ""
