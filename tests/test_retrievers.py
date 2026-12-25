"""BM25, filters and the Chroma index, with a tiny fake embedder (no model download)."""
import math
import re

from retrieval.bm25 import BM25Index, tokenize
from retrieval.filters import chroma_where, matches
from retrieval.vector import VectorIndex

VOCAB = ["revenue", "attrition", "headcount", "tcs", "wipro", "infosys", "profit", "employees"]


def fake_embed(texts):
    """Bag of words over a small vocabulary, normalised: similar words -> similar vectors."""
    out = []
    for t in texts:
        words = re.findall(r"[a-z]+", t.lower())
        v = [float(words.count(w)) for w in VOCAB] + [0.01]
        norm = math.sqrt(sum(x * x for x in v))
        out.append([x / norm for x in v])
    return out


def doc(i, text, company="TCS", fy="FY25", page=1):
    return {"id": i, "text": text, "metadata": {"company": company, "fiscal_year": fy, "pdf_page": page,
                                                "printed_page": "", "type": "text", "table_id": "",
                                                "section": "s", "document_part": "", "source_file": "f.pdf"}}


DOCS = [doc("a", "TCS revenue from operations 2,55,324 crore", page=182),
        doc("b", "TCS attrition in IT services was 13.3%", page=86),
        doc("c", "Wipro attrition was 14.81%", company="Wipro", page=468),
        doc("d", "TCS headcount 607,979 employees", fy="FY24", page=96)]


def test_tokenize_joins_grouped_numbers_and_keeps_decimals():
    assert tokenize("Revenue 2,55,324 (₹ crore), attrition 13.3%") == ["revenue", "255324", "crore", "attrition", "13.3"]


def test_filters_and_chroma_where():
    meta = DOCS[0]["metadata"]
    assert matches(meta, None) and matches(meta, {"company": "TCS"})
    assert matches(meta, {"company": ["TCS", "Wipro"], "fiscal_year": "FY25"})
    assert not matches(meta, {"fiscal_year": "FY24"})
    assert chroma_where(None) is None
    assert chroma_where({"company": "TCS"}) == {"company": "TCS"}
    assert chroma_where({"company": ["TCS", "Wipro"], "fiscal_year": "FY25"}) == {
        "$and": [{"company": {"$in": ["TCS", "Wipro"]}}, {"fiscal_year": "FY25"}]}


def test_bm25_ranks_and_filters():
    # BM25Okapi gives no weight to a term in half the documents or more; filler documents
    # make this tiny corpus behave like the real one (10.7k chunks), where no term is that common.
    filler = [doc(f"f{i}", f"board meeting notice number {i}", page=300 + i) for i in range(8)]
    index = BM25Index(DOCS + filler)
    hits = index.search("TCS attrition rate", k=5)
    assert hits[0][0]["id"] == "b"
    assert [d["id"] for d, _ in index.search("attrition", {"company": "Wipro"})] == ["c"]
    assert index.search("255324 revenue")[0][0]["id"] == "a"  # number matches without its commas
    assert index.search("nothing matches this") == []


def test_vector_index_build_search_filter_and_incremental_update(tmp_path):
    calls = []

    def embed(texts):
        calls.append(len(texts))
        return fake_embed(texts)

    index = VectorIndex(tmp_path / "chroma", embedder=embed, query_prefix="")
    assert index.build(DOCS, log=lambda m: None)["embedded"] == 4

    hits = index.search("attrition", {"company": "TCS"}, k=2)
    assert hits[0][0]["id"] == "b" and hits[0][0]["metadata"]["pdf_page"] == 86
    assert "text_hash" not in hits[0][0]["metadata"]
    assert {d["id"] for d, _ in index.search("headcount", {"fiscal_year": "FY24"}, k=5)} == {"d"}

    # Unchanged docs are not re-embedded; a changed one is; a removed one is deleted.
    changed = [DOCS[0], {**DOCS[1], "text": "TCS attrition fell to 13.3%"}, DOCS[2]]
    calls.clear()
    stats = VectorIndex(tmp_path / "chroma", embedder=embed, query_prefix="").build(changed, log=lambda m: None)
    assert stats == {**stats, "embedded": 1, "removed": 1, "unchanged": 2, "metadata_updated": 0}
    assert index.collection.count() == 3

    # Metadata changed, text the same: metadata updated in place, nothing re-embedded.
    relabelled = [{**changed[0], "metadata": {**changed[0]["metadata"], "row_group": "1/2"}}] + changed[1:]
    calls.clear()
    stats = VectorIndex(tmp_path / "chroma", embedder=embed, query_prefix="").build(relabelled, log=lambda m: None)
    assert stats == {**stats, "embedded": 0, "metadata_updated": 1, "unchanged": 2}
    assert calls == []
    assert index.collection.get(ids=["a"])["metadatas"][0]["row_group"] == "1/2"


def test_vector_search_is_exact_ties_by_id_and_sees_rebuilds(tmp_path):
    same = "TCS attrition in IT services was 13.3%"
    docs = [doc("z", same, page=1), doc("m", same, page=2), doc("a", "TCS revenue", page=3)]
    index = VectorIndex(tmp_path / "chroma", embedder=fake_embed, query_prefix="")
    index.build(docs, log=lambda m: None)
    hits = index.search("attrition", {"company": "TCS"}, k=3)
    assert [d["id"] for d, _ in hits][:2] == ["m", "z"]  # equal scores: id order, whatever the build order
    assert hits[0][1] == hits[1][1] and hits[0][1] > hits[2][1]
    assert index.search("attrition", {"company": "Wipro"}) == []
    index.build(docs + [doc("w", "Wipro attrition", company="Wipro", page=4)], log=lambda m: None)
    assert [d["id"] for d, _ in index.search("attrition", {"company": "Wipro"})] == ["w"]  # cache reloaded
