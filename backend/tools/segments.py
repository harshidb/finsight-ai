"""Revenue by segment from the inline XBRL inside a filing.

SEC's Company Facts API omits dimensional facts, so they can only come from the filing itself.
A breakdown is returned only if its parts add up to consolidated revenue.
"""

import re

from backend.data_providers.sec import CONCEPTS

AXES = {
    "us-gaap:StatementBusinessSegmentsAxis": "business segment",
    "srt:ProductOrServiceAxis": "product or service",
    "srt:StatementGeographicalAxis": "geography",
}
CONTEXT = re.compile(r"<xbrli:context\s[^>]*?id=\"([^\"]+)\"[^>]*>(.*?)</xbrli:context>", re.S)
MEMBER = re.compile(r"<xbrldi:explicitMember\s+dimension=\"([^\"]+)\"\s*>\s*([^<\s]+)\s*<")
FACT = re.compile(r"<ix:nonFraction\s([^>]*)>(.*?)</ix:nonFraction>", re.S)
ATTRIBUTE = re.compile(r"(\w+)=\"([^\"]*)\"")


def _label(member: str) -> str:
    name = member.split(":")[-1].removesuffix("Member").removesuffix("Segment")
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)


def segment_revenue(html: str, period_end: str, total: float) -> dict[str, dict[str, float]]:
    """{axis description: {member: revenue}} for the fiscal year ending `period_end`."""
    contexts: dict[str, tuple[str, str]] = {}
    for context_id, body in CONTEXT.findall(html):
        members = [
            (d, m)
            for d, m in MEMBER.findall(body)
            if not (d == "srt:ConsolidationItemsAxis" and m == "us-gaap:OperatingSegmentsMember")
        ]
        start = re.search(r"startDate>(\d{4}-\d\d-\d\d)<", body)
        end = re.search(r"endDate>(\d{4}-\d\d-\d\d)<", body)
        if len(members) == 1 and members[0][0] in AXES and start and end and end[1] == period_end:
            if int(end[1][:4]) - int(start[1][:4]) <= 1 and start[1] < f"{int(end[1][:4]) - 1}-12-31":
                contexts[context_id] = members[0]

    revenue_tags = {f"us-gaap:{tag}" for tag in CONCEPTS["revenue"]}
    found: dict[str, dict[str, float]] = {}
    for attributes, body in FACT.findall(html):
        attrs = dict(ATTRIBUTE.findall(attributes))
        if attrs.get("name") not in revenue_tags or attrs.get("contextRef") not in contexts:
            continue
        digits = re.sub(r"<[^>]+>|[,\s]", "", body)
        try:
            value = float(digits) * 10 ** int(attrs.get("scale", 0))
        except ValueError:
            continue
        axis, member = contexts[attrs["contextRef"]]
        found.setdefault(AXES[axis], {})[_label(member)] = -value if attrs.get("sign") == "-" else value
    return {
        axis: parts
        for axis, parts in found.items()
        if len(parts) > 1 and total and abs(sum(parts.values()) - total) / abs(total) <= 0.01
    }
