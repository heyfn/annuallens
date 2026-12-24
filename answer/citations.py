"""Source markers -> citations. The LLM cites [S1], [S2], ...; code turns them into
(company, fiscal year, page), so the model never writes a page number and can't invent one.
"""
import re

MARKER_GROUP = re.compile(r"\[(S\d+(?:\s*[,;]\s*S?\d+)*)\]")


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
        labels = []
        for raw in re.split(r"\s*[,;]\s*", match.group(1)):
            n = int(raw.lstrip("S"))
            if not 1 <= n <= len(sources):
                invalid.append(f"S{n}")
                continue
            c = citation(sources[n - 1])
            if c not in used:
                used.append(c)
            if c["label"] not in labels:
                labels.append(c["label"])
        return f"[{'; '.join(labels)}]" if labels else ""

    text = re.sub(r"\]\s*\[(?=S\d)", ", ", text)  # "[S1][S3]" -> "[S1, S3]"
    rendered = MARKER_GROUP.sub(replace, text)
    rendered = re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]{2,}", " ", rendered)).strip()
    return rendered, used, invalid
