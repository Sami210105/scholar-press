"""
Qdrant-only retriever for the Research Paper Analyser.

Replaces FAISS-based retrieval with Qdrant, using session-scoped collections
(filtered by session_id). Provides balanced and multi-query retrieval
compatible with the existing pipeline.
"""

import os
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

from qdrant_client import QdrantClient

from embeddings import embed_query


def get_qdrant_client() -> QdrantClient:
    """Get a Qdrant client from environment."""
    host = os.environ.get("QDRANT_HOST", "localhost")
    port = int(os.environ.get("QDRANT_PORT", "6333"))
    api_key = os.environ.get("QDRANT_API_KEY")
    return QdrantClient(host=host, port=port, api_key=api_key, check_compatibility=False)


def get_collection_name(session_id: str) -> str:
    """Get the Qdrant collection name for a session."""
    return f"session_{session_id}"


def collection_exists(session_id: str, client: Optional[QdrantClient] = None) -> bool:
    """Check if a session's collection exists."""
    if client is None:
        client = get_qdrant_client()
    collections = [c.name for c in client.get_collections().collections]
    return get_collection_name(session_id) in collections


def retrieve_qdrant(
    query: str,
    session_id: str,
    k: int = 5,
    client: Optional[QdrantClient] = None,
) -> list[dict]:
    """
    Search Qdrant for relevant chunks in a session's collection.

    Args:
        query: Search query
        session_id: Session ID (determines collection)
        k: Number of results
        client: Optional Qdrant client

    Returns:
        List of chunk dicts with text, paper_id, source, chunk_index, score
    """
    if client is None:
        client = get_qdrant_client()

    collection_name = get_collection_name(session_id)

    # Check collection exists
    collections = [c.name for c in client.get_collections().collections]
    if collection_name not in collections:
        return []

    query_vector = embed_query(query)

    # Use query_points (new API in qdrant-client >= 1.7)
    results = client.query_points(
        collection_name=collection_name,
        query=query_vector,
        limit=k,
    ).points

    return [
        {
            "text": r.payload.get("text", ""),
            "paper_id": r.payload.get("paper_id", "unknown"),
            "source": r.payload.get("source", "unknown"),
            "chunk_index": r.payload.get("chunk_index", 0),
            "score": r.score,
        }
        for r in results
    ]


# ─── Balanced & Multi-Query Retrieval (compatible with existing pipeline) ───

COMPARISON_QUERIES = {
    "methodology": "technical approach method system architecture design implementation",
    "results": "results findings performance accuracy evaluation metrics outcomes",
    "dataset": "dataset data corpus training evaluation benchmark experiments",
    "limitations": "limitations future work challenges drawbacks constraints",
}


def retrieve_balanced(
    query: str,
    session_id: str,
    k_per_paper: int = 3,
    client: Optional[QdrantClient] = None,
) -> list[dict]:
    """Return the best matches from each indexed paper."""
    client = client or get_qdrant_client()
    collection = get_collection_name(session_id)
    if not client.collection_exists(collection):
        return []

    # Every indexed point belongs to a paper. The point count is an upper
    # bound on groups, so a globally low-scoring paper still gets a group.
    max_groups = client.count(collection, exact=True).count
    if not max_groups:
        return []
    groups = client.query_points_groups(
        collection_name=collection,
        query=embed_query(query),
        group_by="paper_id",
        group_size=k_per_paper,
        limit=max_groups,
        with_payload=True,
    ).groups
    return [dict(hit.payload, score=hit.score) for group in groups for hit in group.hits]


def retrieve_multi_query(
    session_id: str,
    k_per_paper: int = 2,
    client: Optional[QdrantClient] = None,
) -> list[dict]:
    """
    Multi-query retrieval for comparison: runs balanced retrieval for each
    comparison aspect and deduplicates by paper and chunk.

    Returns chunks with 'aspect' field added.
    """
    if client is None:
        client = get_qdrant_client()

    seen_chunks = set()
    all_results = []

    for aspect, query in COMPARISON_QUERIES.items():
        retrieved = retrieve_balanced(query, session_id, k_per_paper=k_per_paper, client=client)
        for chunk in retrieved:
            key = (chunk["paper_id"], chunk["chunk_index"])
            if key not in seen_chunks:
                chunk["aspect"] = aspect
                all_results.append(chunk)
                seen_chunks.add(key)

    return all_results


# ─── Backward-compatible interface (used by report.py, etc.) ───

def retrieve(
    query: str,
    session_id: str,
    k: int = 3,
    client: Optional[QdrantClient] = None,
) -> list[dict]:
    """
    Simple retrieval (backward-compatible with old retriever.py interface).
    """
    return retrieve_qdrant(query, session_id, k, client)