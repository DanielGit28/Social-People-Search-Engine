"""Text embeddings for hybrid search (S1), behind a small provider interface.

Default: fastembed's `minishlab/potion-multilingual-128M`, a static (model2vec) multilingual
model, 256 dims. Measured on a laptop CPU: ~23K profiles/s vs ~56/s for the transformer
`paraphrase-multilingual-MiniLM-L12-v2`, so indexing 200K users takes seconds, not an hour,
and query embedding is sub-millisecond. The trade-off is some semantic quality; a transformer
model or Bedrock Titan can be swapped in behind `Embedder` (see ADR 0008).

Only the profile's *descriptive* text is embedded (title, headline, company, school, city).
Names carry no meaning for a semantic model; names stay with BM25 + fuzzy prefix matching.
"""

import threading
from collections.abc import Sequence
from functools import lru_cache
from typing import Any, Protocol

from core.logs import get_logger

log = get_logger(__name__)

DEFAULT_MODEL = "minishlab/potion-multilingual-128M"
MODEL_DIMS = {
    "minishlab/potion-multilingual-128M": 256,
    "sentence-transformers/all-MiniLM-L6-v2": 384,
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": 384,
}
EMBED_FIELDS = (
    "title",
    "headline",
    "company_name",
    "company_industry",
    "school_name",
    "city_name",
    "country",
)


class Embedder(Protocol):
    dims: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def profile_text(doc: dict[str, Any]) -> str:
    """'Backend Engineer. Backend Engineer | Python · Kafka. Kodama Labs. UCR. Heredia. CR'
    De-duplicates the title when the headline repeats it."""
    parts: list[str] = []
    for field in EMBED_FIELDS:
        value = doc.get(field)
        if value and str(value) not in parts:
            parts.append(str(value))
    return ". ".join(parts)


class FastEmbedder:
    """Loads the model lazily (first use) and once per process; thread-safe."""

    def __init__(self, model: str = DEFAULT_MODEL, batch_size: int = 512) -> None:
        self.model_name = model
        self.dims = MODEL_DIMS.get(model, 0)
        self.batch_size = batch_size
        self._model: Any = None
        self._lock = threading.Lock()

    def _get(self) -> Any:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from fastembed import TextEmbedding  # heavy import, only when used

                    log.info("embeddings.loading", model=self.model_name)
                    self._model = TextEmbedding(self.model_name)
                    if not self.dims:
                        self.dims = len(next(iter(self._model.embed(["probe"]))))
                    log.info("embeddings.loaded", model=self.model_name, dims=self.dims)
        return self._model

    def warm_up(self) -> None:
        self.embed_query("warm up")

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        return [v.tolist() for v in self._get().embed(list(texts), batch_size=self.batch_size)]

    def embed_query(self, text: str) -> list[float]:
        vector: list[float] = next(iter(self._get().query_embed([text]))).tolist()
        return vector


@lru_cache
def get_embedder(model: str = DEFAULT_MODEL) -> FastEmbedder:
    return FastEmbedder(model)


VECTOR_DECIMALS = 4  # JSON payload -62% vs full floats; no meaningful change to cosine


def is_zero(vector: Sequence[float]) -> bool:
    """True for a vector with no direction: empty text, or only words the model doesn't know.
    Cosine similarity is undefined for it, and OpenSearch rejects it at index time."""
    return not any(vector)


def add_embeddings(embedder: Embedder, docs: list[dict[str, Any]]) -> None:
    """In place: docs[i]["embedding"] = vector of its profile text (one batched call).

    A profile with nothing descriptive (a name only) gets no vector: it stays findable by
    name through BM25, and the k-NN side simply never returns it."""
    texts = [profile_text(d) for d in docs]
    has_text = [i for i, t in enumerate(texts) if t]
    vectors = embedder.embed_documents([texts[i] for i in has_text])
    for i, vector in zip(has_text, vectors, strict=True):
        rounded = [round(x, VECTOR_DECIMALS) for x in vector]
        if not is_zero(rounded):
            docs[i]["embedding"] = rounded


def embedder_for(enabled: bool, model: str) -> FastEmbedder | None:
    """The process-wide embedder, loaded and ready (dims known), or None if S1 is off."""
    if not enabled:
        return None
    embedder = get_embedder(model)
    embedder.warm_up()
    return embedder
