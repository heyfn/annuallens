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


def one_per_parent(ranked: list[tuple[dict, float]]) -> list[tuple[dict, float]]:
    """Keep the best-ranked row group of each split table, so one long table cannot fill the
    top k with its own groups. Documents that are not row groups are their own parent."""
    seen, kept = set(), []
    for doc, score in ranked:
        parent = doc["metadata"].get("parent_chunk_id") or doc["id"]
        if parent not in seen:
            seen.add(parent)
            kept.append((doc, score))
    return kept


class Retriever:
    def __init__(self, docs: list[dict] | None = None, bm25: BM25Index | None = None,
                 vector: VectorIndex | None = None, reranker: CrossEncoderReranker | None = None):
        """Every part can be passed in (tests); otherwise loaded from data/ when first needed.
        A reranker passed in is used whatever the config's reranker_model says."""
        self._docs, self._bm25, self._vector, self._reranker = docs, bm25, vector, reranker
        self._rerankers: dict[tuple[str, int], CrossEncoderReranker] = {}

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

    def reranker(self, config: RetrievalConfig) -> CrossEncoderReranker:
        """One loaded model per (model, max_length), kept for later calls."""
        if self._reranker is not None:
            return self._reranker
        key = (config.reranker_model, config.rerank_max_length)
        if key not in self._rerankers:
            self._rerankers[key] = CrossEncoderReranker(*key)
        return self._rerankers[key]

    def retrieve(self, query: str, filters: dict | None = None,
                 config: RetrievalConfig = RetrievalConfig()) -> list[dict]:
        if config.mode == "bm25":
            ranked = self.bm25.search(query, filters, k=config.candidates)
        elif config.mode == "vector":
            ranked = self.vector.search(query, filters, k=config.candidates)
        else:
            keyword = [d for d, _ in self.bm25.search(query, filters, k=config.candidates)]
            semantic = [d for d, _ in self.vector.search(query, filters, k=config.candidates)]
            ranked = rrf([keyword, semantic], k=config.rrf_k)
        if config.one_per_table:  # before reranking, so the cross-encoder sees distinct tables
            ranked = one_per_parent(ranked)
        if config.mode == "hybrid_rerank":
            ranked = self.reranker(config).rerank(query, [d for d, _ in ranked[:config.rerank_top]])
        ranked = ranked[:config.top_k]
        if config.keep_bm25_top and config.mode != "bm25":
            ranked = self._keep_bm25_top(query, filters, config, ranked)
        return [{**doc, "score": round(score, 6), "rank": rank}
                for rank, (doc, score) in enumerate(ranked, start=1)]

    def _keep_bm25_top(self, query, filters, config, ranked):
        """Put BM25's top n into the results if missing, in place of the last ones."""
        shown = {doc["metadata"].get("parent_chunk_id") or doc["id"] for doc, _ in ranked}
        keyword = self.bm25.search(query, filters, k=config.keep_bm25_top)
        if config.one_per_table:
            keyword = one_per_parent(keyword)
        missing = [(doc, 0.0) for doc, _ in keyword
                   if (doc["metadata"].get("parent_chunk_id") or doc["id"]) not in shown]
        if not missing:
            return ranked
        keep = max(0, config.top_k - len(missing))
        return ranked[:keep] + missing[:config.top_k]
