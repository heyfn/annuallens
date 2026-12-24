"""Build or update the Chroma vector index from data/processed.

Only new or changed documents are embedded, so re-running after a small ingestion change
is quick. BM25 needs no build step: it is built in memory when the retriever loads.

Usage:
    python -m retrieval.build_index
"""
from retrieval.documents import load_documents
from retrieval.vector import VectorIndex


def main():
    docs = load_documents()
    print(f"{len(docs)} documents from data/processed")
    stats = VectorIndex().build(docs)
    print(f"done: {stats}")


if __name__ == "__main__":
    main()
