"""The agent's lookup tools. Both return passages in the retriever's hit format
({"id", "text", "metadata"}), so either can be numbered as a source and cited.

    tools.retrieve(query, company, fiscal_year)   filtered hybrid + MiniLM retrieval
    tools.get_table(table_id)                     a whole stored table, plus the parts that
                                                  continue it on later pages (one passage
                                                  per part, so each keeps its own page)
"""
import json
from dataclasses import replace
from pathlib import Path

from retrieval.config import RetrievalConfig
from retrieval.documents import report_default_units, table_text
from retrieval.retriever import Retriever

PROCESSED_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"
# The default hybrid + MiniLM retrieval, plus BM25's top hit always kept: the agent's queries
# name exact line items ("Headcount (including subsidiaries)"), which BM25 ranks first and the
# web-trained reranker can push out of a top 5 (DECISIONS 46).
AGENT_RETRIEVAL = RetrievalConfig(keep_bm25_top=1)
MAX_TABLE_PARTS = 4  # a table continued over more pages than this is cut, to bound the prompt


class Tools:
    def __init__(self, retriever: Retriever | None = None, config: RetrievalConfig = AGENT_RETRIEVAL,
                 processed_dir: Path = PROCESSED_DIR, tables: dict | None = None):
        """`tables` ({id: (table, report default units)}) can be passed in for tests."""
        self.retriever = retriever or Retriever()
        self.config = config
        self.processed_dir = processed_dir
        self._tables = tables

    def retrieve(self, query: str, company: str, fiscal_year: str, top_k: int | None = None) -> list[dict]:
        config = replace(self.config, top_k=top_k) if top_k else self.config
        return self.retriever.retrieve(query, {"company": company, "fiscal_year": fiscal_year}, config)

    @property
    def tables(self) -> dict:
        if self._tables is None:
            self._tables = {}
            for path in sorted(self.processed_dir.glob("*_FY*.json")):
                record = json.loads(path.read_text(encoding="utf-8"))
                units = report_default_units(record["tables"])
                for table in record["tables"]:
                    self._tables[table["id"]] = (table, units)
        return self._tables

    def get_table(self, table_id: str) -> list[dict]:
        if table_id not in self.tables:
            return []
        continued_by = {t["continues_table_id"]: tid for tid, (t, _) in self.tables.items()
                        if t.get("continues_table_id")}
        parts, current = [], table_id
        while current and len(parts) < MAX_TABLE_PARTS:
            table, units = self.tables[current]
            parts.append({
                "id": f"table:{current}",
                "text": table_text(table, table, units),
                "metadata": {"company": table["company"], "fiscal_year": table["fiscal_year"],
                             "pdf_page": table["pdf_page"], "printed_page": table["printed_page"] or "",
                             "section": table["section"], "table_id": current, "type": "table"}})
            current = continued_by.get(current)
        return parts
