"""Write and invalidate session vectors in Qdrant."""

from qdrant_client.models import Distance, PointStruct, VectorParams

from embeddings import embed_texts
from retrieval.qdrant_retriever import get_collection_name, get_qdrant_client


def delete_session_vectors(session_id):
    client = get_qdrant_client()
    collection = get_collection_name(session_id)
    if client.collection_exists(collection):
        client.delete_collection(collection)


def index_chunks(session_id, chunks):
    vectors = embed_texts([chunk["text"] for chunk in chunks], show_progress_bar=False)
    client = get_qdrant_client()
    collection = get_collection_name(session_id)
    delete_session_vectors(session_id)
    client.create_collection(
        collection,
        vectors_config=VectorParams(size=len(vectors[0]), distance=Distance.COSINE),
    )
    client.upload_points(
        collection,
        (PointStruct(id=index, vector=vector.tolist(), payload=chunk)
         for index, (vector, chunk) in enumerate(zip(vectors, chunks))),
        wait=True,
    )
