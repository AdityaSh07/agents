"""Pinecone. The only module that talks to it.

Uses an index with integrated embedding: we send plain text, and Pinecone embeds, searches
and reranks it in one call. Failures are raised, never returned as "nothing found".
"""
import sys
from functools import lru_cache

import meteorjson
from langchain_core.documents import Document

# orjson, which Pinecone uses, has serious security holes and no fixed version (December 2026).
# meteorjson is a repaired copy of it. This line must stay above the Pinecone imports.
sys.modules["orjson"] = meteorjson

from pinecone import Pinecone
from pinecone.index import Index

from app.config import NotConfigured, get_settings

CANDIDATES = 10  # found by vector search, then reranked
UPSERT_BATCH = 90  # Pinecone accepts at most 96 text records per call
DELETE_BATCH = 1000


def is_configured() -> bool:
    s = get_settings()
    return bool(s.pinecone_api_key and s.pinecone_index)


@lru_cache
def _client() -> Pinecone:
    if not is_configured():
        raise NotConfigured("Set PINECONE_API_KEY and PINECONE_INDEX in .env")
    return Pinecone(api_key=get_settings().pinecone_api_key)


@lru_cache
def _index() -> Index:
    return _client().index(get_settings().pinecone_index)


def _ensure_index() -> None:
    s = get_settings()
    indexes = _client().indexes
    if not indexes.exists(s.pinecone_index):
        indexes.create_for_model(
            name=s.pinecone_index, cloud=s.pinecone_cloud, region=s.pinecone_region,
            embed={"model": s.pinecone_embed_model, "field_map": {"text": "text"}},
        )
    elif indexes.describe(s.pinecone_index).embed is None:
        raise NotConfigured(
            f"The Pinecone index '{s.pinecone_index}' was not created with integrated "
            "embedding. Set a new name in PINECONE_INDEX and it will be created for you."
        )


def upsert_clauses(clauses: list[Document]) -> set[str]:
    """Add or update every clause. Returns the ids written."""
    _ensure_index()
    records = [{"_id": c.id, "text": c.page_content, **c.metadata} for c in clauses]
    for start in range(0, len(records), UPSERT_BATCH):
        _index().upsert_records(
            records=records[start:start + UPSERT_BATCH],
            namespace=get_settings().pinecone_namespace,
        )
    return {r["_id"] for r in records}


def delete_all_except(keep: set[str]) -> int:
    """Remove records left over from earlier documents."""
    namespace = get_settings().pinecone_namespace
    stored = [item.id for page in _index().list(namespace=namespace) for item in page.vectors]
    stale = [i for i in stored if i not in keep]
    for start in range(0, len(stale), DELETE_BATCH):
        _index().delete(ids=stale[start:start + DELETE_BATCH], namespace=namespace)
    return len(stale)


def search(query: str, top_n: int) -> list[Document]:
    """Best clauses for `query`, reranked against that same query, highest score first.

    The score is in metadata["relevance_score"].
    """
    s = get_settings()
    response = _index().search(
        namespace=s.pinecone_namespace,
        top_k=CANDIDATES,
        inputs={"text": query},
        fields=["text", "clause_id", "title", "doc", "page"],
        rerank={"model": s.pinecone_rerank_model, "rank_fields": ["text"], "top_n": top_n},
    )
    documents = []
    for hit in response.result.hits:
        metadata = dict(hit.fields)
        documents.append(Document(
            id=hit.id, page_content=metadata.pop("text"),
            metadata={**metadata, "relevance_score": hit.score},
        ))
    return documents
