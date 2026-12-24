"""Per-company query rewrite: the deterministic stand-in for an agent's sub-queries.

A question naming several companies retrieves poorly inside one company's filter: it matches
text about comparisons, not that company's figure (DECISIONS 37). Replacing the list with
the one company being looked up gives the retriever and the reranker a cleaner target.
Shared by the retrieval eval and the Phase 3 answer step.
"""
import re

COMPANY = r"(?:Infosys|TCS|Wipro)"
COMPANY_LIST = re.compile(rf"\b{COMPANY}(?:\s*,\s*{COMPANY})*,?\s+and\s+{COMPANY}\b"
                          r"|\bthe three companies\b|(?<=[Ww]hich )company\b")


def per_company_query(question: str, company: str) -> str:
    """'Compare the attrition rates of Infosys, TCS and Wipro for FY25.' ->
    'Compare the attrition rates of TCS for FY25.'
    'Which company reported the highest operating margin?' -> 'Which TCS reported ...'
    Raises ValueError when there is no list to replace, so a new phrasing can't silently
    fall back to the raw question."""
    rewritten = COMPANY_LIST.sub(company, question)
    if rewritten == question:
        raise ValueError(f"no list of companies to replace in: {question!r}")
    return rewritten
