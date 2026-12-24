"""Metadata filters shared by every retriever: company and fiscal year.

A filter value is one string or a list of strings: {"company": "TCS", "fiscal_year":
["FY24", "FY25"]}. Missing or None means no restriction.
"""

FILTER_KEYS = ("company", "fiscal_year")


def _values(filters: dict | None, key: str) -> list[str] | None:
    value = (filters or {}).get(key)
    if value is None:
        return None
    return [value] if isinstance(value, str) else list(value)


def matches(metadata: dict, filters: dict | None) -> bool:
    for key in FILTER_KEYS:
        allowed = _values(filters, key)
        if allowed is not None and metadata[key] not in allowed:
            return False
    return True


def chroma_where(filters: dict | None) -> dict | None:
    """The same filters as a Chroma `where` clause."""
    clauses = []
    for key in FILTER_KEYS:
        allowed = _values(filters, key)
        if allowed is not None:
            clauses.append({key: allowed[0]} if len(allowed) == 1 else {key: {"$in": allowed}})
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}
