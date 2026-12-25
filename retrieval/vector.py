"""Vector search: bge-small-en-v1.5 embeddings in a persistent Chroma collection.

Embeddings are computed here (sentence-transformers, normalised) and handed to Chroma, so
the model is explicit and can be swapped without touching the store. Documents are stored
with a hash of their index text: rebuilding re-embeds only what changed, and removes
documents that no longer exist.

Search is exact, not Chroma's HNSW (DECISIONS 49): on first search every stored vector is
loaded into one numpy matrix (11k x 384 floats, ~17 MB), and a query is scored against all
documents passing the filter. Ties are broken by id. So results depend only on the stored
vectors, not on how the HNSW graph happened to be built, and are identical across rebuilds.
"""
import hashlib
import time
from pathlib import Path

import numpy as np

from retrieval.filters import matches

ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = ROOT / "data" / "index" / "chroma"
MODEL_NAME = "BAAI/bge-small-en-v1.5"
# BGE v1.5 is trained with this instruction on queries (not on passages) for retrieval.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
COLLECTION = "chunks"
ADD_BATCH = 256


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class SentenceTransformerEmbedder:
    """texts -> list of normalised vectors. Loaded on first use (model load takes seconds)."""

    def __init__(self, model_name: str = MODEL_NAME, batch_size: int = 32):
        self.model_name, self.batch_size, self.model = model_name, batch_size, None

    def __call__(self, texts: list[str]) -> list[list[float]]:
        if self.model is None:
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(self.model_name, device="cpu")
        return self.model.encode(texts, batch_size=self.batch_size, normalize_embeddings=True,
                                 show_progress_bar=False).tolist()


class VectorIndex:
    def __init__(self, path: Path = INDEX_DIR, embedder=None, query_prefix: str = QUERY_PREFIX):
        import chromadb
        from chromadb.config import Settings

        path.mkdir(parents=True, exist_ok=True)
        # Telemetry off: nothing about the reports or queries leaves this machine.
        client = chromadb.PersistentClient(path=str(path), settings=Settings(anonymized_telemetry=False))
        self.collection = client.get_or_create_collection(
            COLLECTION, configuration={"hnsw": {"space": "cosine"}})
        self.embed = embedder or SentenceTransformerEmbedder()
        self.query_prefix = query_prefix
        self._store = None  # (ids, texts, metadatas, unit-length matrix), loaded on first search
        self._masks: dict = {}

    def build(self, docs: list[dict], log=print) -> dict:
        """Embed new or changed documents, update metadata that changed on its own (no
        re-embedding), delete removed documents. Returns counts."""
        existing = self.collection.get(include=["metadatas"])
        stored = dict(zip(existing["ids"], existing["metadatas"]))
        wanted = {d["id"]: d for d in docs}
        removed = [i for i in stored if i not in wanted]
        full_meta = {d["id"]: {**d["metadata"], "text_hash": text_hash(d["text"])} for d in docs}
        todo = [d for d in docs if (stored.get(d["id"]) or {}).get("text_hash") != text_hash(d["text"])]
        todo_ids = {d["id"] for d in todo}
        meta_only = [i for i in wanted if i in stored and i not in todo_ids and stored[i] != full_meta[i]]
        if removed:
            self.collection.delete(ids=removed)
        for n in range(0, len(meta_only), ADD_BATCH):
            ids = meta_only[n:n + ADD_BATCH]
            self.collection.update(ids=ids, metadatas=[full_meta[i] for i in ids])

        start = time.perf_counter()
        for n in range(0, len(todo), ADD_BATCH):
            batch = todo[n:n + ADD_BATCH]
            self.collection.upsert(
                ids=[d["id"] for d in batch],
                embeddings=self.embed([d["text"] for d in batch]),
                documents=[d["text"] for d in batch],
                metadatas=[full_meta[d["id"]] for d in batch])
            done = n + len(batch)
            elapsed = time.perf_counter() - start
            log(f"embedded {done}/{len(todo)} in {elapsed:.0f}s "
                f"(~{elapsed / done * (len(todo) - done) / 60:.0f} min left)")
        self._store, self._masks = None, {}  # reload on next search
        return {"embedded": len(todo), "metadata_updated": len(meta_only), "removed": len(removed),
                "unchanged": len(docs) - len(todo) - len(meta_only),
                "seconds": round(time.perf_counter() - start, 1)}

    def _load(self):
        """All stored vectors as one matrix, rows in id order (not storage order, which can
        differ between builds)."""
        if self._store is None:
            got = self.collection.get(include=["embeddings", "documents", "metadatas"])
            order = sorted(range(len(got["ids"])), key=lambda i: got["ids"][i])
            ids = [got["ids"][i] for i in order]
            texts = [got["documents"][i] for i in order]
            metas = [{k: v for k, v in got["metadatas"][i].items() if k != "text_hash"} for i in order]
            matrix = np.asarray([got["embeddings"][i] for i in order], dtype=np.float32).reshape(len(ids), -1)
            norms = np.linalg.norm(matrix, axis=1, keepdims=True)
            matrix /= np.where(norms == 0, 1, norms)
            self._store = (ids, texts, metas, matrix)
        return self._store

    def _rows(self, filters: dict | None) -> np.ndarray:
        """Row numbers of the documents passing the filters, cached per filter."""
        key = repr(sorted((filters or {}).items()))
        if key not in self._masks:
            _, _, metas, _ = self._load()
            self._masks[key] = np.array([i for i, m in enumerate(metas) if matches(m, filters)], dtype=np.int64)
        return self._masks[key]

    def search(self, query: str, filters: dict | None = None, k: int = 50) -> list[tuple[dict, float]]:
        """Top k (document, cosine similarity) pairs among documents passing the filters,
        by exact search; equal scores are ordered by id."""
        ids, texts, metas, matrix = self._load()
        rows = self._rows(filters)
        if len(rows) == 0:
            return []
        q = np.asarray(self.embed([self.query_prefix + query])[0], dtype=np.float32)
        q /= np.linalg.norm(q) or 1.0
        scores = matrix[rows] @ q
        best = np.lexsort((rows, -scores))[:k]  # by score, then by row (= id order)
        return [({"id": ids[rows[j]], "text": texts[rows[j]], "metadata": metas[rows[j]]}, float(scores[j]))
                for j in best]
