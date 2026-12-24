"""Cross-encoder reranking, by default with cross-encoder/ms-marco-MiniLM-L-6-v2.

A cross-encoder reads the query and one document together, so it can tell "attrition in
FY25" from "attrition in FY24" in a way two separate embeddings cannot. It is too slow to
run over the corpus, so it only rescores the fused top candidates. BAAI/bge-reranker-base
can be chosen in RetrievalConfig, but takes 7-36 s a query on this CPU (DECISIONS.md 36).
"""
from retrieval.config import MINILM_RERANKER

MODEL_NAME = MINILM_RERANKER
MAX_LENGTH = 256  # tokens of query + document; the context header comes first in the document


class CrossEncoderReranker:
    def __init__(self, model_name: str = MODEL_NAME, max_length: int = MAX_LENGTH, scorer=None):
        """scorer: optional function (query, texts) -> scores, used in tests."""
        self.model_name, self.max_length, self.scorer, self.model = model_name, max_length, scorer, None

    def scores(self, query: str, texts: list[str]) -> list[float]:
        if self.scorer is not None:
            return list(self.scorer(query, texts))
        if self.model is None:  # loaded on first use: the model is ~1 GB
            from sentence_transformers import CrossEncoder
            self.model = CrossEncoder(self.model_name, max_length=self.max_length, device="cpu")
        return self.model.predict([(query, t) for t in texts], show_progress_bar=False).tolist()

    def rerank(self, query: str, docs: list[dict]) -> list[tuple[dict, float]]:
        """All docs with their cross-encoder score, best first."""
        if not docs:
            return []
        scored = zip(docs, self.scores(query, [d["text"] for d in docs]))
        return sorted(scored, key=lambda pair: pair[1], reverse=True)
