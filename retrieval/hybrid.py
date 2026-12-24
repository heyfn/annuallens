"""Reciprocal rank fusion: merge ranked lists using ranks only, never raw scores.

score(d) = sum over lists of 1 / (k + rank of d in that list), rank starting at 1.
BM25 scores and cosine similarities are on unrelated scales; ranks are comparable.
"""


def rrf(rankings: list[list[dict]], k: int = 60) -> list[tuple[dict, float]]:
    """Fused (document, score) pairs, best first. Ties keep first-seen order."""
    scores: dict[str, float] = {}
    docs: dict[str, dict] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, start=1):
            scores[doc["id"]] = scores.get(doc["id"], 0.0) + 1.0 / (k + rank)
            docs.setdefault(doc["id"], doc)
    order = sorted(scores, key=lambda i: scores[i], reverse=True)  # stable: ties keep insertion order
    return [(docs[i], scores[i]) for i in order]
