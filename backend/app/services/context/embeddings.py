"""Text embeddings for semantic ranking, using the organization's own provider.

Vectors are computed per pull request and discarded afterwards; nothing is
written to a vector store, so team messages are not retained (ZDR). If the
provider has no embedding endpoint or the call fails, ranking falls back to
lexical scoring and this returns None.
"""
import logging
from typing import List, Optional

import httpx

from app.core.config import settings
from app.services.intelligence.llm_engine import get_effective_key

logger = logging.getLogger(__name__)

GEMINI_EMBED_MODEL = "gemini-embedding-001"
OPENAI_EMBED_MODEL = "text-embedding-3-small"
OLLAMA_EMBED_MODEL = "nomic-embed-text"
_MAX_CHARS = 2000


async def embed_texts(texts: List[str], provider: str = "gemini", api_key: Optional[str] = None,
                      client: Optional[httpx.AsyncClient] = None) -> Optional[List[List[float]]]:
    if not texts or not settings.EMBEDDINGS_ENABLED:
        return None
    clipped = [(t or " ")[:_MAX_CHARS] for t in texts]
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=20.0)
    try:
        provider = (provider or "gemini").lower()
        if provider == "gemini":
            key = get_effective_key(api_key)
            if not key:
                return None
            response = await client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_EMBED_MODEL}:batchEmbedContents",
                headers={"x-goog-api-key": key},
                json={"requests": [
                    {"model": f"models/{GEMINI_EMBED_MODEL}", "content": {"parts": [{"text": t}]}, "outputDimensionality": 768}
                    for t in clipped
                ]},
            )
            if response.status_code != 200:
                logger.info("Gemini embeddings unavailable (HTTP %s); using lexical ranking", response.status_code)
                return None
            return [e.get("values") or [] for e in response.json().get("embeddings", [])]
        if provider == "openai":
            if not api_key:
                return None
            response = await client.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": OPENAI_EMBED_MODEL, "input": clipped},
            )
            if response.status_code != 200:
                logger.info("OpenAI embeddings unavailable (HTTP %s); using lexical ranking", response.status_code)
                return None
            data = sorted(response.json().get("data", []), key=lambda d: d.get("index", 0))
            return [d.get("embedding") or [] for d in data]
        if provider == "ollama":
            base = (settings.OLLAMA_BASE_URL or "http://localhost:11434").rstrip("/")
            response = await client.post(f"{base}/api/embed", json={"model": OLLAMA_EMBED_MODEL, "input": clipped})
            if response.status_code != 200:
                logger.info("Ollama embeddings unavailable (HTTP %s); pull %s to enable them", response.status_code, OLLAMA_EMBED_MODEL)
                return None
            return response.json().get("embeddings")
    except Exception as exc:
        logger.info("Embedding call failed (%s); using lexical ranking", exc)
        return None
    finally:
        if owns_client:
            await client.aclose()
    return None
