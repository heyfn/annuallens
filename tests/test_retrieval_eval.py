from eval.retrieval_eval import first_rank, hit_rates, mrr, run_mode


def hit(company, fy, page, rank):
    return {"metadata": {"company": company, "fiscal_year": fy, "pdf_page": page}, "rank": rank}


def test_first_rank_matches_report_and_page():
    hits = [hit("TCS", "FY24", 182, 1), hit("TCS", "FY25", 182, 2), hit("TCS", "FY25", 182, 3)]
    assert first_rank(hits, "TCS", "FY25", 182) == 2   # FY24's page 182 is a different page
    assert first_rank(hits, "Wipro", "FY25", 182) is None


QUESTIONS = [
    {"id": "q1", "question": "revenue", "sources": [{"company": "TCS", "fiscal_year": "FY25", "pdf_page": 1}]},
    {"id": "q2", "question": "margin", "sources": [{"company": "TCS", "fiscal_year": "FY25", "pdf_page": 2},
                                                   {"company": "Wipro", "fiscal_year": "FY25", "pdf_page": 9}]},
]


class FakeRetriever:
    """Returns TCS FY25 pages 1, 2 at ranks 6, 1 and nothing for Wipro; records filters."""

    def __init__(self):
        self.filters = []

    def retrieve(self, query, filters, config):
        self.filters.append(filters)
        if filters and filters["company"] == "Wipro":
            return []
        return [hit("TCS", "FY25", 2, 1)] + [hit("TCS", "FY25", 50 + r, r) for r in range(2, 6)] + [hit("TCS", "FY25", 1, 6)]


def test_run_mode_one_filtered_call_per_report_and_scores():
    retriever = FakeRetriever()
    result = run_mode(retriever, QUESTIONS, "bm25")
    assert retriever.filters == [{"company": "TCS", "fiscal_year": "FY25"}, None,
                                 {"company": "TCS", "fiscal_year": "FY25"},
                                 {"company": "Wipro", "fiscal_year": "FY25"}, None]
    ranks = result["filtered"]
    assert sorted(ranks.values(), key=str) == [1, 6, None]
    assert hit_rates(ranks, QUESTIONS, 5) == (1 / 3, 0.0)      # only q2's TCS source in top 5
    assert hit_rates(ranks, QUESTIONS, 10) == (2 / 3, 0.5)     # q1 hit; q2 misses Wipro
    assert mrr(ranks) == (1 / 6 + 1 + 0) / 3
