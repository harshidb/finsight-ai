"""SEC filing HTML -> text -> sections, using only the standard library."""

import re
from html.parser import HTMLParser

SKIP = {"script", "style", "head", "title", "ix:header"}
BLOCK = {"p", "div", "br", "tr", "li", "table", "h1", "h2", "h3", "h4", "h5", "h6"}
VOID = {"br", "img", "hr", "meta", "input", "link"}

HEADING = re.compile(
    r"^\s*(?:part\s+[iv]+\s*[,.\-—–]?\s*)?item\s+(\d{1,2}[a-c]?)\s*[.:\-—–]?\s*(.{0,150})$",
    re.IGNORECASE | re.MULTILINE,
)
NAMES = (
    ("risk factors", "risk_factors"),
    ("discussion and analysis", "mdna"),
    ("management's discussion", "mdna"),
    ("market risk", "market_risk"),
    ("financial statements", "financial_statements"),
    ("legal proceedings", "legal"),
    ("business", "business"),
)


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []  # tags that opened a skipped region

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            if tag == "br":
                self.parts.append("\n")
            return
        style = (dict(attrs).get("style") or "").replace(" ", "").lower()
        if self.hidden or tag in SKIP or "display:none" in style:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag in self.hidden:
                del self.hidden[len(self.hidden) - 1 - self.hidden[::-1].index(tag) :]
            return
        if tag in BLOCK:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    lines = (re.sub(r"\s+", " ", line).strip() for line in "".join(parser.parts).split("\n"))
    return "\n".join(line for line in lines if line)


def split_sections(text: str) -> dict[str, str]:
    """Section key -> body. Headings repeat in the table of contents, so keep the longest body."""
    matches = list(HEADING.finditer(text))
    sections: dict[str, str] = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        title = match.group(2).lower().replace("’", "'")
        key = next((k for phrase, k in NAMES if phrase in title), None)
        if key is None:
            continue
        body = text[match.end() : end].strip()
        if len(body) > len(sections.get(key, "")):
            sections[key] = body
    return sections
