"""Vector search: bge-small-en-v1.5 embeddings in a persistent Chroma collection.

Embeddings are computed here (sentence-transformers, normalised) and handed to Chroma, so
the model is explicit and can be swapped without touching the store. Documents are stored
with a hash of their index text: rebuilding re-embeds only what changed, and removes
documents that no longer exist.
"""
import hashlib
import time
from pathlib import Path

from retrieval.filters import chroma_where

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
        return {"embedded": len(todo), "metadata_updated": len(meta_only), "removed": len(removed),
                "unchanged": len(docs) - len(todo) - len(meta_only),
                "seconds": round(time.perf_counter() - start, 1)}

    def search(self, query: str, filters: dict | None = None, k: int = 50) -> list[tuple[dict, float]]:
        """Top k (document, cosine similarity) pairs among documents passing the filters."""
        result = self.collection.query(
            query_embeddings=self.embed([self.query_prefix + query]), n_results=k,
            where=chroma_where(filters), include=["documents", "metadatas", "distances"])
        hits = []
        for i, text, meta, dist in zip(result["ids"][0], result["documents"][0],
                                       result["metadatas"][0], result["distances"][0]):
            meta = {key: v for key, v in meta.items() if key != "text_hash"}
            hits.append(({"id": i, "text": text, "metadata": meta}, 1.0 - dist))
        return hits
