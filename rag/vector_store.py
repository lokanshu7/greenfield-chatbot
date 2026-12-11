import json
import re

import faiss
import numpy as np
from google import genai

from config import (
    KNOWLEDGE_BASE_PATH,
    VECTOR_INDEX_DIR,
    GEMINI_API_KEY,
    EMBEDDING_MODEL,
)

client = genai.Client(api_key=GEMINI_API_KEY)


def load_document() -> str:
    return KNOWLEDGE_BASE_PATH.read_text(encoding="utf-8")


def create_chunks() -> list[dict]:
    document = load_document()
    sections = re.split(r"^##\s+", document, flags=re.MULTILINE)

    chunks = []
    for index, section in enumerate(sections[1:], start=1):
        heading, content = section.split("\n", 1)
        chunks.append({
            "chunk_id": f"kb_{index:03d}",
            "section": heading.strip(),
            "content": content.strip(),
            "source": "knowledge_base.md",
        })
    return chunks


def generate_embedding(text: str) -> list[float]:
    response = client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=text,
    )
    return response.embeddings[0].values


def generate_chunk_embeddings():
    chunks = create_chunks()
    embeddings = []

    for chunk in chunks:
        text = f"{chunk['section']}\n{chunk['content']}"
        embeddings.append(generate_embedding(text))

    return chunks, np.array(embeddings, dtype=np.float32)


def build_vector_index():
    chunks, embeddings = generate_chunk_embeddings()

    faiss.normalize_L2(embeddings)
    dimension = embeddings.shape[1]
    index = faiss.IndexFlatIP(dimension)
    index.add(embeddings)

    faiss.write_index(index, str(VECTOR_INDEX_DIR / "index.faiss"))
    (VECTOR_INDEX_DIR / "chunks.json").write_text(
        json.dumps(chunks, indent=4, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"Indexed {index.ntotal} chunks successfully")


if __name__ == "__main__":
    build_vector_index()
