import os
import json
import pickle
import uuid
import shutil
import tempfile
from io import BytesIO
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from retrieval.qdrant_retriever import retrieve_balanced, retrieve_multi_query, collection_exists
from llm.comparator import compare_papers_hierarchical
from llm.extractor import extract_methodology
from llm.flowchart import generate_mermaid
from ingestion.loader import load_pdfs, read_pdf
from ingestion.chunker import chunk_documents
from retrieval.qdrant_store import index_chunks, delete_session_vectors
from session_access import SESSIONS_DIR
from storage.minio_client import download_paper_from_minio, list_session_papers
from store import postgres_store


def create_session():
    session_id = str(uuid.uuid4())[:8]
    session_dir = os.path.join(SESSIONS_DIR, session_id)
    os.makedirs(os.path.join(session_dir, "papers"), exist_ok=False)
    return session_id


def get_session_paths(session_id):
    base = os.path.join(SESSIONS_DIR, session_id)
    return {
        "papers": os.path.join(base, "papers"),
        "index":  os.path.join(base, "index", "papers.index"),
        "chunks": os.path.join(base, "index", "chunks.pkl"),
    }


def cleanup_session(session_id):
    session_dir = os.path.join(SESSIONS_DIR, session_id)
    if os.path.exists(session_dir):
        shutil.rmtree(session_dir)
        print(f"Session {session_id} cleaned up")


def build_session_index(session_id, use_qdrant=True):
    """Build vectors and citation chunks from the same paper snapshot."""
    keys = sorted(list_session_papers(session_id))
    paths = get_session_paths(session_id)
    docs = [
        read_pdf(BytesIO(download_paper_from_minio(key)), key.split("/", 1)[1])
        for key in keys
    ]
    if not keys and os.path.isdir(paths["papers"]):
        docs = load_pdfs(paths["papers"])
    if not docs:
        raise ValueError("No PDFs found in session. Upload papers first.")
    empty = [doc["source"] for doc in docs if not doc["text"].strip()]
    if empty:
        raise ValueError("No extractable text in: " + ", ".join(empty))
    chunks = chunk_documents(docs)
    for index, chunk in enumerate(chunks):
        chunk["chunk_index"] = index

    # Remove the readiness marker before changing the vector collection.
    # Publish the new marker only after all vectors have been written.
    destination = Path(paths["chunks"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.unlink(missing_ok=True)
    if use_qdrant:
        index_chunks(session_id, chunks)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
            temporary_path = Path(output.name)
            pickle.dump(chunks, output)
        temporary_path.replace(destination)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    postgres_store.update_session_chunk_count(session_id, len(chunks))
    return None, chunks


def invalidate_session_index(session_id):
    postgres_store.invalidate_session_reports(session_id)
    Path(get_session_paths(session_id)["chunks"]).unlink(missing_ok=True)
    delete_session_vectors(session_id)


def load_session_index(session_id):
    """Load session chunks (no FAISS index with Qdrant)."""
    paths = get_session_paths(session_id)
    with open(paths["chunks"], "rb") as f:
        chunks = pickle.load(f)
    return None, chunks  # No FAISS index with Qdrant


def extract_methodology_for_paper(pid, session_id):
    """Single paper methodology extraction — runs in thread pool"""
    retrieved = retrieve_balanced(
        "methodology approach technical steps implementation system architecture",
        session_id, k_per_paper=5
    )
    paper_chunks = [c for c in retrieved if c["paper_id"] == pid]
    methodology = extract_methodology(pid, paper_chunks)
    mermaid = generate_mermaid(methodology)
    return methodology, {"paper_id": pid, "mermaid": mermaid}


def index_is_ready(session_id):
    return os.path.exists(get_session_paths(session_id)["chunks"]) and collection_exists(session_id)


def generate_report(session_id, use_langgraph=False):
    """
    Generate analysis report for a session.

    Args:
        session_id: The session ID
        use_langgraph: If True, use LangGraph multi-agent pipeline for comparison
    """
    print("Step 1: Building session index...")
    if index_is_ready(session_id):
        _, chunks = load_session_index(session_id)
    else:
        _, chunks = build_session_index(session_id)

    paper_ids = sorted({c["paper_id"] for c in chunks})
    print(f"Generating report for {len(paper_ids)} papers")

    print("\nStep 2: Running comparison...")
    comparison_chunks = retrieve_multi_query(session_id, k_per_paper=2)

    # Use LangGraph pipeline if requested and available
    if use_langgraph:
        try:
            from llm.langgraph_agent import run_agent_pipeline
            print("  Using LangGraph multi-agent pipeline...")
            agent_result = run_agent_pipeline(
                question="Compare these research papers",
                papers=[{"paper_id": pid} for pid in paper_ids],
                retrieved_chunks=comparison_chunks,
            )
            comparison = agent_result.get("synthesis", {}).get("raw", "{}")
            if isinstance(comparison, str):
                comparison = json.loads(comparison)
        except Exception as e:
            print(f"  LangGraph failed, falling back to hierarchical: {e}")
            comparison = compare_papers_hierarchical(comparison_chunks)
    else:
        comparison = compare_papers_hierarchical(comparison_chunks)

    print("\nStep 3: Extracting methodology per paper (parallel)...")
    methodologies = []
    flowcharts = []

    # run all methodology extractions in parallel
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {
            executor.submit(extract_methodology_for_paper, pid, session_id): pid
            for pid in paper_ids
        }
        for future in as_completed(futures):
            pid = futures[future]
            try:
                methodology, flowchart = future.result()
                methodologies.append(methodology)
                flowcharts.append(flowchart)
                print(f"  [OK] {pid}")
            except Exception as e:
                print(f"  [FAIL] {pid}: {e}")

    print("\nStep 4: Assembling final report...")
    report = {
        "papers":        comparison.get("papers", []),
        "comparisons":   comparison.get("comparisons", []),
        "methodologies": methodologies,
        "flowcharts":    flowcharts,
    }

    return report, chunks