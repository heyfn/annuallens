"""Pick one value per variable from what the extract step found, by two fixed rules.

1. Basis: the basis the plan asked for (consolidated unless the question says standalone)
   wins. When the other basis was also found, a note records it, so the answer can mention
   it. If only another basis was found, it is used, and a note says so.
2. Restated figures: when the same figure for the same period came from two reports (e.g.
   FY24 EPS in the FY24 report and as the comparative column of the FY25 report), the later
   report's figure wins. If the two differ by more than 0.5%, a note gives both, so the
   answer can say the figure was restated (q27: the 1:1 bonus issue halved FY24 EPS).

Candidates come from the extract step:
    {"name": "eps_24", "value": 10.44, "unit": "INR", "basis": "consolidated", "source": 3}
where `source` is the 1-based number of the passage it was read from. The report it came
from is that passage's fiscal_year.
"""
import re

from agent.calculator import parse_unit

BASIS_ORDER = ("consolidated", "standalone")
RESTATED_TOLERANCE = 0.005


def numbers_in(text: str) -> list[float]:
    """Every number printed in the text: '2,55,324' -> 255324, '(2,628)' -> 2628, '13.3%' -> 13.3."""
    return [float(m.replace(",", "")) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]


def appears_in(value, text: str) -> bool:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        target = abs(float(value))
        return any(abs(n - target) <= 1e-9 * max(1.0, target) for n in numbers_in(text))
    return str(value).strip().lower() in text.lower()


def verify_sources(candidates: list[dict], sources: list[dict]) -> list[dict]:
    """Check each value against the passage it cites. If it is not printed there but is
    printed in another passage, the citation moves to the first (best-ranked) such passage;
    if it is printed nowhere
    (e.g. the model converted units), the candidate is kept and marked unverified.
    The LLM's attribution then never decides which report a figure came from."""
    checked = []
    for c in candidates:
        source = c.get("source")
        valid = isinstance(source, int) and 1 <= source <= len(sources)
        if valid and appears_in(c["value"], sources[source - 1]["text"]):
            checked.append({**c, "verified": True})
            continue
        elsewhere = [i for i, s in enumerate(sources, start=1) if appears_in(c["value"], s["text"])]
        if elsewhere:
            checked.append({**c, "source": elsewhere[0], "verified": True, "moved_from": source})
        elif valid:
            checked.append({**c, "verified": False})
    return checked


def _report_year(candidate: dict, sources: list[dict]) -> str:
    return sources[candidate["source"] - 1]["metadata"]["fiscal_year"]


def _comparable(candidate: dict) -> float | None:
    """The value in base units (rupees, dollars) when it has a scale, so INR crore and INR
    million figures can be compared."""
    value = candidate["value"]
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    currency, scale = parse_unit(candidate.get("unit"))
    return float(value) * scale


def _differ(a: dict, b: dict) -> bool:
    x, y = _comparable(a), _comparable(b)
    if x is None or y is None:
        return str(a["value"]).strip().lower() != str(b["value"]).strip().lower()
    if x == y:
        return False
    return abs(x - y) > RESTATED_TOLERANCE * max(abs(x), abs(y))


def _show(candidate: dict) -> str:
    return f"{candidate['value']} {candidate.get('unit') or ''}".strip() + f" [S{candidate['source']}]"


def resolve(plan_variables: list[dict], candidates: list[dict], sources: list[dict]) -> tuple[dict, list[str]]:
    """Returns ({name: chosen value with notes}, names with no usable value)."""
    resolved, missing = {}, []
    for var in plan_variables:
        name = var["name"]
        found = [c for c in candidates if c.get("name") == name and c.get("value") not in (None, "")
                 and isinstance(c.get("source"), int) and 1 <= c["source"] <= len(sources)]
        if not found:
            missing.append(name)
            continue
        notes, facts = [], {}
        wanted = (var.get("basis") or "consolidated").lower()
        same_basis = [c for c in found if (c.get("basis") or "").lower() == wanted]
        other_bases = [c for c in found if (c.get("basis") or "").lower() in BASIS_ORDER
                       and (c.get("basis") or "").lower() != wanted]
        if same_basis:
            pool = same_basis
            if other_bases:
                o = other_bases[0]
                notes.append(f"{o['basis']} figure also reported: {_show(o)}; {wanted} used")
                facts["other_basis"] = o
        elif other_bases:
            pool = other_bases
            notes.append(f"no {wanted} figure found; {pool[0]['basis']} figure used")
            facts["basis_used_instead"] = pool[0]["basis"]
        else:
            pool = found  # basis not stated (e.g. a KPI that has only one form), or segment-level
            stated = sorted({(c.get("basis") or "").lower() for c in pool} - {"", "other"})
            if stated:
                notes.append(f"only a {'/'.join(stated)} figure was found, not a {wanted} one")
                facts["basis_used_instead"] = "/".join(stated)
        # verified values first, then the later report (restated figures)
        pool = sorted(pool, key=lambda c: (c.get("verified", True), _report_year(c, sources)), reverse=True)
        chosen = pool[0]
        for older in pool[1:]:
            if _report_year(older, sources) != _report_year(chosen, sources) and _differ(chosen, older):
                notes.append(f"restated: the {_report_year(chosen, sources)} report gives {_show(chosen)}, "
                             f"the {_report_year(older, sources)} report gave {_show(older)}; "
                             f"the later (restated) figure is used")
                facts["restated_from"] = {**older, "report": _report_year(older, sources)}
                break
        resolved[name] = {**chosen, "report": _report_year(chosen, sources), "notes": notes, **facts}
    return resolved, missing
