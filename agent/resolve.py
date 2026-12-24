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
from agent.calculator import parse_unit

BASIS_ORDER = ("consolidated", "standalone")
RESTATED_TOLERANCE = 0.005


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
        notes = []
        wanted = (var.get("basis") or "consolidated").lower()
        same_basis = [c for c in found if (c.get("basis") or "").lower() == wanted]
        other_bases = [c for c in found if (c.get("basis") or "").lower() in BASIS_ORDER
                       and (c.get("basis") or "").lower() != wanted]
        if same_basis:
            pool = same_basis
            if other_bases:
                o = other_bases[0]
                notes.append(f"{o['basis']} figure also reported: {_show(o)}; {wanted} used")
        elif other_bases:
            pool = other_bases
            notes.append(f"no {wanted} figure found; {pool[0]['basis']} figure used")
        else:
            pool = found  # basis not stated (e.g. a KPI that has only one form)
        pool = sorted(pool, key=lambda c: _report_year(c, sources), reverse=True)  # later report first
        chosen = pool[0]
        for older in pool[1:]:
            if _report_year(older, sources) != _report_year(chosen, sources) and _differ(chosen, older):
                notes.append(f"restated: the {_report_year(chosen, sources)} report gives {_show(chosen)}, "
                             f"the {_report_year(older, sources)} report gave {_show(older)}; "
                             f"the later (restated) figure is used")
                break
        resolved[name] = {**chosen, "report": _report_year(chosen, sources), "notes": notes}
    return resolved, missing
