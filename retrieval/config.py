"""Retrieval settings. One object switches every mode, so the eval can run each in turn."""
from dataclasses import dataclass

MODES = ("bm25", "vector", "hybrid", "hybrid_rerank")
BGE_RERANKER = "BAAI/bge-reranker-base"
MINILM_RERANKER = "cross-encoder/ms-marco-MiniLM-L-6-v2"


@dataclass(frozen=True)
class RetrievalConfig:
    mode: str = "hybrid_rerank"  # bm25 | vector | hybrid | hybrid_rerank
    candidates: int = 50         # taken from each retriever before fusion
    rrf_k: int = 60              # reciprocal rank fusion constant (Cormack et al., 2009)
    rerank_top: int = 15         # fused results the cross-encoder rescores
    reranker_model: str = MINILM_RERANKER  # bge-reranker-base: 7-36 s a query on this CPU
    rerank_max_length: int = 256  # tokens of query + passage given to the cross-encoder
    top_k: int = 8               # results returned; the answer step uses 5-8
    one_per_table: bool = True   # keep only the best row group of each split table
    keep_bm25_top: int = 0       # BM25's top n always kept in the results (exact line items the
                                 # reranker undervalues); they replace the last places

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {self.mode!r}")
