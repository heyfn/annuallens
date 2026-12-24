"""Keyword search: BM25 (rank_bm25) over the index text of every chunk.

One index over all reports; filters are applied as a mask after scoring, so IDF is
computed over the whole corpus and a term's weight does not change with the filter.
Building it takes a few seconds, so it is built in memory on load, not persisted.
"""
import re

from rank_bm25 import BM25Okapi

from retrieval.filters import matches

TOKEN = re.compile(r"[a-z0-9]+(?:\.\d+)?")


def tokenize(text: str) -> list[str]:
    """Lowercase words and numbers. Commas inside numbers are dropped, so '2,55,324' (Indian
    grouping) and '255,324' both become '255324'; decimals stay whole ('13.3')."""
    text = re.sub(r"(?<=\d),(?=\d)", "", text.lower())
    return TOKEN.findall(text)


class BM25Index:
    def __init__(self, docs: list[dict]):
        self.docs = docs
        self.bm25 = BM25Okapi([tokenize(d["text"]) for d in docs])

    def search(self, query: str, filters: dict | None = None, k: int = 50) -> list[tuple[dict, float]]:
        """Top k (document, score) pairs among documents passing the filters."""
        scores = self.bm25.get_scores(tokenize(query))
        ranked = sorted((i for i, d in enumerate(self.docs) if matches(d["metadata"], filters)),
                        key=lambda i: scores[i], reverse=True)
        return [(self.docs[i], float(scores[i])) for i in ranked[:k] if scores[i] > 0]
