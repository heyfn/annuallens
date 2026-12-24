"""Retrieval settings. One object switches every mode, so the eval can run each in turn."""
from dataclasses import dataclass

MODES = ("bm25", "vector", "hybrid", "hybrid_rerank")


@dataclass(frozen=True)
class RetrievalConfig:
    mode: str = "hybrid_rerank"  # bm25 | vector | hybrid | hybrid_rerank
    candidates: int = 50         # taken from each retriever before fusion
    rrf_k: int = 60              # reciprocal rank fusion constant (Cormack et al., 2009)
    rerank_top: int = 30         # fused results the cross-encoder rescores
    top_k: int = 8               # results returned; the answer step uses 5-8

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {self.mode!r}")
