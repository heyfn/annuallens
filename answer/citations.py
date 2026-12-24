"""Source markers -> citations. The LLM cites [S1], [S2], ...; code turns them into
(company, fiscal year, page), so the model never writes a page number and can't invent one.
"""
import re

# A bracket group holding at least one marker: "[S1]", "[ S1 ]", "[S1, S3]", "[formula, S7]".
MARKER_GROUP = re.compile(r"\[([^\[\]]*?\bS\d+\b[^\[\]]*)\]")
MARKER = re.compile(r"\bS(\d+)\b")


def page_label(printed_page, pdf_page) -> str:
    """'p. 179', 'pp. 42-43' for a spread, or 'PDF p. 15' when no printed number was found."""
    if printed_page in (None, ""):
        return f"PDF p. {pdf_page}"
    return f"pp. {printed_page}" if "-" in str(printed_page) else f"p. {printed_page}"


def citation(source: dict) -> dict:
    m = source["metadata"]
    return {"company": m["company"], "fiscal_year": m["fiscal_year"],
            "printed_page": m["printed_page"] or None, "pdf_page": m["pdf_page"],
            "label": f"{m['company']} {m['fiscal_year']}, {page_label(m['printed_page'], m['pdf_page'])}"}


def resolve(text: str, sources: list[dict]) -> tuple[str, list[dict], list[str]]:
    """Replace markers with readable citations.
    Returns (text with '[TCS FY25, p. 179]' in place of '[S1]', citations in order of first
    use with duplicates removed, markers that name no source). Unknown markers are dropped
    from the text, so a wrong reference is never shown as a citation."""
    used: list[dict] = []
    invalid: list[str] = []

    def replace(match: re.Match) -> str:
        inner = match.group(1)
        labels = []
        for raw in MARKER.findall(inner):
            n = int(raw)
            if not 1 <= n <= len(sources):
                invalid.append(f"S{n}")
                continue
            c = citation(sources[n - 1])
            if c not in used:
                used.append(c)
            if c["label"] not in labels:
                labels.append(c["label"])
        # Anything else in the brackets (seen: a formula, "[(12.56-20.89)/20.89 x 100, S7, S6]")
        # is kept as text in parentheses, outside the citation.
        other = re.sub(r"^[\s,;]+|[\s,;]+$", "", MARKER.sub("", inner))
        other = re.sub(r"(\s*[,;]\s*)+$", "", other)
        cited = f"[{'; '.join(labels)}]" if labels else ""
        return f"({other}) {cited}".strip() if other else cited

    text = re.sub(r"\]\s*\[(?=\s*S\d)", ", ", text)  # "[S1][S3]" -> "[S1, S3]"
    rendered = MARKER_GROUP.sub(replace, text)
    rendered = re.sub(r"[^\S\n]+([.,;:])", r"\1", re.sub(r"[^\S\n]{2,}", " ", rendered)).strip()
    return rendered, used, invalid
