import json
from functools import lru_cache

import faiss
import numpy as np

from config import VECTOR_INDEX_DIR, TOP_K
from rag.vector_store import generate_embedding


@lru_cache(maxsize=1)
def load_vector_index():
    index = faiss.read_index(
        str(VECTOR_INDEX_DIR / "index.faiss")
    )

    chunks = json.loads(
        (VECTOR_INDEX_DIR / "chunks.json").read_text(
            encoding="utf-8"
        )
    )

    return index, chunks


def retrieve(query: str, top_k: int = TOP_K) -> list[dict]:
    index, chunks = load_vector_index()

    # Generate query embedding
    query_embedding = np.array(
        [generate_embedding(query)],
        dtype=np.float32
    )

    faiss.normalize_L2(query_embedding)

    # Search relevant chunks
    scores, indices = index.search(
        query_embedding,
        min(top_k, index.ntotal)
    )

    return [
        {
            **chunks[idx],
            "score": float(score)
        }
        for score, idx in zip(scores[0], indices[0])
        if idx >= 0
    ]
