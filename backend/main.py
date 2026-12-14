import os
import time
import traceback
import re
import uuid
from pathlib import Path
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from typing import List

from report import (
    cleanup_session, create_session, generate_report, index_is_ready, invalidate_session_index,
    load_session_index,
)
from session_access import owned_session, owner_digest, require_owner, set_owner
from storage.minio_client import delete_session_papers, list_session_papers, upload_paper_to_minio
from store import postgres_store

# Initialize Postgres tables on startup
postgres_store.init_db()

app = FastAPI(title="Research Paper Analyser API")

cors_origins = os.environ.get("CORS_ORIGINS", "").split()
if cors_origins and "*" not in cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )


@app.get("/health")
def health():
    try:
        postgres_store.check_connection()
    except Exception as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ok"}


def _model_entry(model_id: str):
    return {
        "id": model_id,
        "object": "model",
        "created": int(time.time()),
        "owned_by": "research-paper-analyser",
    }


@app.get("/v1/models")
@app.get("/models")
def list_models():
    """
    OpenAI-compatible model listing.

    OpenAI-compatible clients (IDE AI plugins, LangChain, LiteLLM, etc.) probe
    `<base_url>/models` on startup to discover what a provider offers. They
    fall back to a default model when this 404s, which is noisy in the logs and
    can push clients at the wrong model. Advertising the models this backend
    actually serves keeps those clients pinned to the right one.
    """
    return {
        "object": "list",
        "data": [
            _model_entry("research-paper-analyser"),
            _model_entry("gpt-oss-120b"),
        ],
    }


@app.get("/api/sessions")
def list_sessions(request: Request, limit: int = Query(50, ge=1, le=100)):
    digest = owner_digest(request)
    return {"sessions": postgres_store.list_sessions(limit, owner_digest=digest) if digest else []}


@app.get("/api/session/{session_id}", dependencies=[Depends(owned_session)])
def get_session_info(session_id: str):
    return postgres_store.get_session(session_id)


@app.post("/session")
def new_session(request: Request, response: Response):
    session_id = create_session()
    try:
        postgres_store.create_session(session_id, owner_digest=set_owner(request, response))
    except Exception:
        cleanup_session(session_id)
        raise
    return {"session_id": session_id}


@app.post("/upload/{session_id}", dependencies=[Depends(owned_session)])
def upload_papers(session_id: str, files: List[UploadFile] = File(...)):
    names = [file.filename for file in files]
    if any(not name or not 4 < len(name) <= 255 or not name.lower().endswith(".pdf")
           or re.search(r"[/\\:\x00-\x1f]", name) for name in names):
        raise HTTPException(400, "Upload PDF files with valid filenames.")
    if len({name.casefold() for name in names}) != len(names):
        raise HTTPException(400, "Each PDF in the upload must have a unique filename.")
    max_size = 50 * 1024 * 1024
    for file in files:
        if file.size is not None and file.size > max_size:
            raise HTTPException(413, "Each PDF must be 50 MB or smaller.")
        if b"%PDF-" not in file.file.read(1024):
            raise HTTPException(400, f"{file.filename} has no PDF header.")
        file.file.seek(0)

    existing_names = {key.split("/", 1)[1] for key in list_session_papers(session_id)}
    existing_by_case = {name.casefold(): name for name in existing_names}
    if any(existing_by_case.get(name.casefold(), name) != name for name in names):
        raise HTTPException(400, "A PDF with that filename already exists in this session.")
    invalidate_session_index(session_id)
    object_keys = []
    for file in files:
        key = upload_paper_to_minio(session_id, file.file, file.filename)
        postgres_store.add_paper(session_id, file.filename, key, file.filename[:-4][:50])
        object_keys.append(key)
    return {"session_id": session_id, "uploaded": names,
            "object_keys": object_keys, "count": len(names)}


def queue_session_task(session_id: str, task):
    from cache.redis_cache import broker_reachable

    if not broker_reachable():
        raise HTTPException(503, "Celery broker is unavailable.")
    task_id = str(uuid.uuid4())
    postgres_store.register_task(session_id, task_id)
    task.apply_async(args=[session_id], task_id=task_id)
    return {"task_id": task_id, "status": "started", "poll_endpoint": f"/tasks/{task_id}"}


@app.post("/ingest/{session_id}", dependencies=[Depends(owned_session)])
@app.post("/tasks/ingest/{session_id}", dependencies=[Depends(owned_session)])
def start_ingestion(session_id: str, request: dict | list[str] | None = None):
    from cache.redis_cache import ingest_papers_task

    keys = set(list_session_papers(session_id))
    requested = request.get("object_keys") if isinstance(request, dict) else request
    if not keys:
        raise HTTPException(400, "Upload papers before starting ingestion.")
    if requested and (not isinstance(requested, list)
                      or any(not isinstance(key, str) or key not in keys for key in requested)):
        raise HTTPException(400, "Every object key must belong to this session.")
    return queue_session_task(session_id, ingest_papers_task)


@app.post("/report/{session_id}", dependencies=[Depends(owned_session)])
def get_report(session_id: str):
    try:
        report, chunks = generate_report(session_id)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(422, str(exc)) from exc
    postgres_store.update_session(session_id, report_data=report)
    return {"session_id": session_id, "report": report, "total_chunks": len(chunks)}


@app.get("/chunk/{session_id}/{chunk_index}", dependencies=[Depends(owned_session)])
def get_chunk(session_id: str, chunk_index: int):
    try:
        _, chunks = load_session_index(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Session index not found") from exc
    for chunk in chunks:
        if chunk["chunk_index"] == chunk_index:
            return chunk
    raise HTTPException(404, "Chunk not found")


@app.delete("/session/{session_id}", dependencies=[Depends(owned_session)])
def delete_session(session_id: str):
    from cache import celery_app
    from retrieval.qdrant_store import delete_session_vectors

    postgres_store.update_session(session_id, status="deleting")
    delete_session_papers(session_id)
    delete_session_vectors(session_id)
    if celery_app:
        for task_id in postgres_store.session_tasks(session_id):
            celery_app.AsyncResult(task_id).forget()
    cleanup_session(session_id)
    Path("evaluation_results", f"{session_id}_eval.json").unlink(missing_ok=True)
    postgres_store.delete_session(session_id)
    return {"deleted": session_id}


@app.post("/tasks/report/{session_id}", dependencies=[Depends(owned_session)])
def start_async_report(session_id: str):
    from cache.redis_cache import generate_report_task

    return queue_session_task(session_id, generate_report_task)


@app.get("/tasks/{task_id}")
def get_task_status(task_id: str, request: Request):
    from cache.redis_cache import get_task_status as read_status

    session_id = postgres_store.task_session(task_id)
    if not session_id:
        raise HTTPException(404, "Task not found")
    require_owner(session_id, request)
    status = read_status(task_id)
    result = status.get("result") or {}
    if result.get("report_ready"):
        result["report"] = postgres_store.get_task_report(task_id)
        if result["report"] is None:
            raise HTTPException(410, "This report has expired. Generate a new report.")
    return status


@app.post("/classify")
def classify_intent(request: dict):
    """
    Classify a user query into an intent using Laya (or keyword fallback).

    Request body: {"query": str, "papers": list[dict] (optional)}
    Returns: intent, confidence, routing, pipeline info
    """
    try:
        from routing.laya_classifier import classify_query, route_intent
        query = request.get("query", "")
        papers = request.get("papers", [])
        if not query:
            raise HTTPException(status_code=400, detail="Query is required")
        result = classify_query(query, papers or None)
        result["pipeline"] = route_intent(result["intent"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Unified Query Endpoint (Laya-routed) ──────────────────────────────

@app.post("/query/{session_id}", dependencies=[Depends(owned_session)])
def query_session(session_id: str, request: dict):
    """
    Unified query endpoint: classifies intent via Laya and routes to the
    appropriate pipeline.

    Request body: {"query": str}

    Routes:
    - chitchat/metadata (answer_question + low complexity) -> direct answer
    - single-paper question (answer_question) -> Qdrant RAG + LLM
    - compare_papers -> async Celery task (LangGraph agent)
    - extract_method -> async Celery task (methodology extraction)
    - summarize -> async Celery task (report generation)
    - evaluate_rag -> sync RAGAS evaluation
    """
    try:
        from routing.laya_classifier import classify_query, route_intent
        from retrieval.qdrant_retriever import retrieve_qdrant
        from llm.provider import call_llm
        from store import postgres_store

        query = request.get("query", "")
        if not query:
            raise HTTPException(status_code=400, detail="Query is required")

        # Get session papers for context
        session = postgres_store.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

        papers = postgres_store.get_session_papers(session_id)

        # Classify intent
        classification = classify_query(query, papers)
        intent = classification["intent"]
        confidence = classification["confidence"]
        routing = route_intent(intent)

        # Path 1a: Metadata questions (answer_question) -> direct Postgres answer
        if intent == "answer_question":
            q_lower = query.lower()
            if any(w in q_lower for w in ["how many", "count", "number of", "list papers", "what papers"]):
                return {
                    "session_id": session_id,
                    "intent": intent,
                    "route": "direct",
                    "answer": f"Session {session_id} has {session.get('paper_count', 0)} papers and {session.get('chunk_count', 0)} indexed chunks.",
                    "classification": classification,
                }

        # Path 1b: Direct answer (chitchat) -> low confidence answer_question
        if intent == "answer_question" and confidence < 0.5:
            # Low confidence -> treat as chitchat
            return {
                "session_id": session_id,
                "intent": intent,
                "route": "direct",
                "answer": "I'm here to help analyze your research papers. Ask me about methodologies, results, comparisons, or request a summary.",
                "classification": classification,
            }

        # Path 2: Single-paper RAG (answer_question with sufficient confidence)
        if intent == "answer_question":
            # Check if collection exists
            if not index_is_ready(session_id):
                return {
                    "session_id": session_id,
                    "intent": intent,
                    "route": "single_rag",
                    "error": "No indexed papers found. Upload and index papers first.",
                    "classification": classification,
                }

            # Retrieve relevant chunks
            retrieved = retrieve_qdrant(query, session_id, k=5)

            if not retrieved:
                return {
                    "session_id": session_id,
                    "intent": intent,
                    "route": "single_rag",
                    "answer": "No relevant passages found in the indexed papers.",
                    "classification": classification,
                }

            # Build context
            context = "\n\n".join([
                f"[Paper: {c['paper_id']}, Chunk: {c['chunk_index']}]\n{c['text']}"
                for c in retrieved
            ])

            # Call LLM
            messages = [
                {
                    "role": "system",
                    "content": "You are a research assistant. Answer the question using only the provided contexts. Be concise and factual. If the contexts don't contain the answer, say so. Cite paper_id and chunk_index in your answer."
                },
                {
                    "role": "user",
                    "content": f"Contexts:\n{context}\n\nQuestion: {query}"
                }
            ]

            answer = call_llm(messages, temperature=0.1, max_tokens=512)

            return {
                "session_id": session_id,
                "intent": intent,
                "route": "single_rag",
                "answer": answer,
                "retrieved_chunks": [
                    {"paper_id": c["paper_id"], "chunk_index": c["chunk_index"], "score": c.get("score")}
                    for c in retrieved
                ],
                "classification": classification,
            }

        # Path 3: Async Celery tasks (compare_papers, extract_method, summarize)
        if intent in ("compare_papers", "extract_method", "summarize"):
            from cache.redis_cache import generate_report_task

            return {
                **queue_session_task(session_id, generate_report_task),
                "session_id": session_id,
                "intent": intent,
                "route": "async",
                "classification": classification,
            }

        # Path 4: Sync evaluation
        if intent == "evaluate_rag":
            from evaluation.evaluator import evaluate_rag_pipeline, save_evaluation_results
            # Use a default test set or require questions in request
            test_questions = request.get("test_questions", [
                {"question": "What is the main methodology used in these papers?"},
                {"question": "What datasets were used for evaluation?"},
                {"question": "What are the key limitations mentioned?"},
            ])
            results = evaluate_rag_pipeline(session_id, test_questions)
            save_evaluation_results(results)
            return {
                "session_id": session_id,
                "intent": intent,
                "route": "sync_eval",
                "results": results,
                "classification": classification,
            }

        # Fallback
        return {
            "session_id": session_id,
            "intent": intent,
            "route": "unknown",
            "error": f"No handler for intent: {intent}",
            "classification": classification,
        }

    except HTTPException:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/agent/analyze")
def run_agent_analysis(request: dict):
    """Run the LangGraph multi-agent pipeline for analysis."""
    try:
        from llm.langgraph_agent import run_agent_pipeline

        question = request.get("question", "")
        papers = request.get("papers", [])
        retrieved_chunks = request.get("retrieved_chunks", [])

        if not question:
            raise HTTPException(status_code=400, detail="Question is required")

        result = run_agent_pipeline(question, papers, retrieved_chunks)
        return result
    except ImportError as e:
        raise HTTPException(
            status_code=500,
            detail=f"LangGraph not available. Run: pip install langgraph — {e}",
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/agent/analyze_with_feedback")
def run_agent_with_feedback(request: dict, http_request: Request):
    """Run the LangGraph agent with human feedback (checkpoint resume)."""
    try:
        from llm.langgraph_agent import run_agent_with_feedback
        from retrieval.qdrant_retriever import retrieve_multi_query
        from store import postgres_store

        question = request.get("question", "")
        session_id = request.get("session_id", "")
        feedback = request.get("feedback", "")
        thread_id = request.get("thread_id", "")

        if not question:
            raise HTTPException(status_code=400, detail="Question is required")
        if not session_id:
            raise HTTPException(status_code=400, detail="session_id is required")
        if not feedback:
            raise HTTPException(status_code=400, detail="feedback is required")

        require_owner(session_id, http_request)

        # Get papers and retrieve chunks
        papers = postgres_store.get_session_papers(session_id)
        paper_list = [{"paper_id": p.get("paper_id", "")} for p in papers]

        # Retrieve chunks for the question
        retrieved_chunks = retrieve_multi_query(session_id, k_per_paper=2)

        if not thread_id:
            thread_id = f"agent_{session_id}_{hash(question) % 10000}"

        result = run_agent_with_feedback(
            question=question,
            papers=paper_list,
            retrieved_chunks=retrieved_chunks,
            feedback=feedback,
        )
        return {"thread_id": thread_id, "result": result}
    except ImportError as e:
        raise HTTPException(
            status_code=500,
            detail=f"LangGraph not available. Run: pip install langgraph — {e}",
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/evaluate/{session_id}", dependencies=[Depends(owned_session)])
def evaluate_session(session_id: str, test_questions: list[dict]):
    """
    Evaluate the RAG pipeline for a session using RAGAS.

    Request body: list of {"question": str, "ground_truth": str (optional)}
    Returns: per-query scores + aggregate scores.
    """
    try:
        from evaluation.evaluator import evaluate_rag_pipeline, save_evaluation_results
        results = evaluate_rag_pipeline(session_id, test_questions)
        save_evaluation_results(results)
        return results
    except ImportError as e:
        raise HTTPException(
            status_code=500,
            detail=f"RAGAS not installed. Run: pip install ragas datasets — {e}",
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
