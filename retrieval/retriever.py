"""The one entry point: retrieve(query, filters, config) -> ranked hits.

Modes (RetrievalConfig.mode):
  bm25           keyword search only
  vector         embedding search only
  hybrid         BM25 + vector, merged with reciprocal rank fusion
  hybrid_rerank  hybrid, then a cross-encoder rescores the fused top `rerank_top`

Each hit is {"id", "text", "metadata", "score", "rank"}; `score` is on the scale of the
step that produced the final order (BM25, cosine, RRF or cross-encoder).
"""
from retrieval.bm25 import BM25Index
from retrieval.config import RetrievalConfig
from retrieval.documents import load_documents
from retrieval.hybrid import rrf
from retrieval.reranker import CrossEncoderReranker
from retrieval.vector import VectorIndex


class Retriever:
    def __init__(self, docs: list[dict] | None = None, bm25: BM25Index | None = None,
                 vector: VectorIndex | None = None, reranker: CrossEncoderReranker | None = None):
        """Every part can be passed in (tests); otherwise loaded from data/ when first needed."""
        self._docs, self._bm25, self._vector, self._reranker = docs, bm25, vector, reranker

    @property
    def bm25(self) -> BM25Index:
        if self._bm25 is None:
            self._docs = self._docs if self._docs is not None else load_documents()
            self._bm25 = BM25Index(self._docs)
        return self._bm25

    @property
    def vector(self) -> VectorIndex:
        if self._vector is None:
            self._vector = VectorIndex()
        return self._vector

    @property
    def reranker(self) -> CrossEncoderReranker:
        if self._reranker is None:
            self._reranker = CrossEncoderReranker()
        return self._reranker

    def retrieve(self, query: str, filters: dict | None = None,
                 config: RetrievalConfig = RetrievalConfig()) -> list[dict]:
        if config.mode == "bm25":
            ranked = self.bm25.search(query, filters, k=config.top_k)
        elif config.mode == "vector":
            ranked = self.vector.search(query, filters, k=config.top_k)
        else:
            keyword = [d for d, _ in self.bm25.search(query, filters, k=config.candidates)]
            semantic = [d for d, _ in self.vector.search(query, filters, k=config.candidates)]
            ranked = rrf([keyword, semantic], k=config.rrf_k)
            if config.mode == "hybrid_rerank":
                ranked = self.reranker.rerank(query, [d for d, _ in ranked[:config.rerank_top]])
        return [{**doc, "score": round(score, 6), "rank": rank}
                for rank, (doc, score) in enumerate(ranked[:config.top_k], start=1)]
