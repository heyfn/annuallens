"""RRF, reranker and the mode switch, with fake parts (no models)."""
import pytest

from retrieval.config import RetrievalConfig
from retrieval.hybrid import rrf
from retrieval.reranker import CrossEncoderReranker
from retrieval.retriever import Retriever


def d(i):
    return {"id": i, "text": f"text {i}", "metadata": {"company": "TCS", "fiscal_year": "FY25"}}


def test_rrf_rewards_documents_ranked_well_by_both():
    fused = rrf([[d("a"), d("b"), d("c")], [d("c"), d("a"), d("x")]], k=60)
    ids = [doc["id"] for doc, _ in fused]
    assert ids[:2] == ["a", "c"]            # in both lists, near the top
    assert set(ids) == {"a", "b", "c", "x"}
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 62)


def test_reranker_orders_by_score():
    reranker = CrossEncoderReranker(scorer=lambda q, texts: [len(t) for t in texts])
    docs = [{"id": "s", "text": "ab"}, {"id": "l", "text": "abcdef"}]
    assert [doc["id"] for doc, _ in reranker.rerank("q", docs)] == ["l", "s"]
    assert reranker.rerank("q", []) == []


class FakeSearch:
    def __init__(self, ids):
        self.ids, self.calls = ids, []

    def search(self, query, filters=None, k=50):
        self.calls.append((query, filters, k))
        return [(d(i), 1.0 / (n + 1)) for n, i in enumerate(self.ids[:k])]


def make():
    bm25, vector = FakeSearch(["a", "b", "c"]), FakeSearch(["c", "a", "x"])
    reranker = CrossEncoderReranker(scorer=lambda q, texts: [{"text x": 9}.get(t, 0) for t in texts])
    return Retriever(docs=[], bm25=bm25, vector=vector, reranker=reranker), bm25, vector


@pytest.mark.parametrize("mode, expected", [
    ("bm25", ["a", "b", "c"]),
    ("vector", ["c", "a", "x"]),
    ("hybrid", ["a", "c", "b", "x"]),
    ("hybrid_rerank", ["x", "a", "c", "b"]),   # the reranker moves x to the top
])
def test_modes(mode, expected):
    retriever, _, _ = make()
    hits = retriever.retrieve("q", {"company": "TCS"}, RetrievalConfig(mode=mode, top_k=4))
    assert [h["id"] for h in hits] == expected
    assert [h["rank"] for h in hits] == list(range(1, len(expected) + 1))


def test_keep_bm25_top_replaces_the_last_place():
    retriever, _, _ = make()  # reranked: x, a, c, b; BM25's top is a
    hits = retriever.retrieve("q", None, RetrievalConfig(top_k=2, keep_bm25_top=1))
    assert [h["id"] for h in hits] == ["x", "a"]            # a already shown: unchanged
    retriever.bm25.ids = ["b", "a", "c"]
    hits = retriever.retrieve("q", None, RetrievalConfig(top_k=2, keep_bm25_top=1))
    assert [h["id"] for h in hits] == ["x", "b"]            # b put in place of the last one


def test_filters_and_candidate_count_reach_both_retrievers():
    retriever, bm25, vector = make()
    retriever.retrieve("attrition", {"company": "TCS", "fiscal_year": "FY25"},
                       RetrievalConfig(mode="hybrid", candidates=50))
    assert bm25.calls == vector.calls == [("attrition", {"company": "TCS", "fiscal_year": "FY25"}, 50)]


def test_one_row_group_per_table():
    def group(i, parent):
        return {**d(i), "metadata": {**d(i)["metadata"], "parent_chunk_id": parent}}
    ids = [("t_g1", "t"), ("t_g2", "t"), ("a", "a"), ("t_g3", "t"), ("b", "b")]

    class Groups(FakeSearch):
        def search(self, query, filters=None, k=50):
            return [(group(i, p), 1.0 / (n + 1)) for n, (i, p) in enumerate(ids)]

    retriever = Retriever(docs=[], vector=Groups([]))
    hits = retriever.retrieve("q", None, RetrievalConfig(mode="vector", top_k=3))
    assert [h["id"] for h in hits] == ["t_g1", "a", "b"]
    hits = retriever.retrieve("q", None, RetrievalConfig(mode="vector", top_k=3, one_per_table=False))
    assert [h["id"] for h in hits] == ["t_g1", "t_g2", "a"]


def test_unknown_mode_is_rejected():
    with pytest.raises(ValueError):
        RetrievalConfig(mode="magic")


def test_reranker_follows_config_and_is_reused():
    from retrieval.config import BGE_RERANKER, MINILM_RERANKER
    retriever = Retriever(docs=[])
    first = retriever.reranker(RetrievalConfig())
    assert (first.model_name, first.max_length) == (MINILM_RERANKER, 256)   # the default
    assert retriever.reranker(RetrievalConfig()) is first                   # loaded once, reused
    base = retriever.reranker(RetrievalConfig(reranker_model=BGE_RERANKER, rerank_max_length=512))
    assert base is not first and (base.model_name, base.max_length) == (BGE_RERANKER, 512)
