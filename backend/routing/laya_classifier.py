"""
Laya intent classifier for the Research Paper Analyser.

Uses Laya (open-source Jev, Apache 2.0) — a non-autoregressive System 1
decision engine — to classify user queries into typed intents and route
them to the right pipeline. Single forward pass, ~35ms, calibrated
probabilities, no token generation.

Intents:
  compare_papers   -> LangGraph multi-agent comparison pipeline
  extract_method  -> Celery methodology-extraction worker
  summarize        -> Celery report-generation worker
  evaluate_rag     -> LLM-as-judge evaluation pipeline
  answer_question  -> Direct RAG Q&A (retrieval + LLM answer)

Usage:
    from routing.laya_classifier import classify_query
    result = classify_query("Compare the methodologies of these papers")
    # {"intent": "compare_papers", "confidence": 0.94, "routing": {...}}
"""

import os
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

# Laya is optional — the app works without it (falls back to keyword routing)
try:
    from laya import Router
    LAYA_AVAILABLE = True
except ImportError:
    LAYA_AVAILABLE = False
    Router = None


# ── Intent definitions ──────────────────────────────────────────────

INTENT_QUESTIONS = {
    "intent": {
        "type": "choice",
        "instructions": "What is the user trying to do with their research papers?",
        "criteria": {
            "compare_papers": "compare, contrast, differences, similarities, versus, vs, side by side",
            "extract_method": "method, methodology, approach, how did they do, pipeline, framework, architecture",
            "summarize": "summarize, summary, overview, tl;dr, gist, main points, key findings",
            "evaluate_rag": "evaluate, evaluation, quality, faithfulness, accuracy, benchmark, metrics",
            "answer_question": "what, who, when, where, which, explain, define, is, are, does, can",
        },
    },
    "confidence": {
        "type": "score",
        "instructions": "How confident are you in this routing decision?",
        "criteria": ["low", "medium", "high"],
    },
    "needs_deep_analysis": {
        "type": "noul",
        "instructions": "Does this query require multi-step reasoning or deep analysis?",
    },
}


# ── Singleton router ────────────────────────────────────────────────

_router: Optional["Router"] = None


def get_router() -> Optional["Router"]:
    """
    Get the Laya Router singleton.

    The router is NOT auto-initialized (checkpoint download can be slow).
    Call init_router() explicitly to enable Laya routing.
    Until then, classify_query() uses keyword fallback.
    """
    return _router


def init_router(timeout: int = 120) -> bool:
    """
    Explicitly initialize the Laya Router (downloads checkpoints).

    Args:
        timeout: Max seconds to wait for download

    Returns:
        True if router is ready, False if failed/timed out
    """
    global _router
    if _router is not None:
        return True
    if not LAYA_AVAILABLE:
        return False

    import threading
    result = [None]
    error = [None]

    def _init():
        try:
            result[0] = Router()
        except Exception as e:
            error[0] = e

    t = threading.Thread(target=_init, daemon=True)
    t.start()
    t.join(timeout=timeout)

    if t.is_alive():
        print(f"Laya init timed out ({timeout}s) — keyword fallback will be used")
        return False
    if error[0] is not None:
        print(f"Laya init failed: {error[0]} — keyword fallback will be used")
        return False

    _router = result[0]
    print("Laya Router initialized")
    return True


# ── Keyword fallback (when Laya is not installed) ───────────────────

def keyword_classify(query: str) -> dict:
    """Simple keyword-based intent classification as fallback."""
    q = query.lower()

    if any(w in q for w in ["compare", "contrast", "difference", "similarity", "versus", " vs ", "side by side"]):
        return {"intent": "compare_papers", "confidence": 0.7, "method": "keyword"}
    if any(w in q for w in ["method", "methodology", "approach", "how did", "pipeline", "framework", "architecture"]):
        return {"intent": "extract_method", "confidence": 0.7, "method": "keyword"}
    if any(w in q for w in ["summar", "overview", "tl;dr", "gist", "main point", "key finding"]):
        return {"intent": "summarize", "confidence": 0.7, "method": "keyword"}
    if any(w in q for w in ["evaluat", "quality", "faithfulness", "accuracy", "benchmark", "metric"]):
        return {"intent": "evaluate_rag", "confidence": 0.7, "method": "keyword"}

    return {"intent": "answer_question", "confidence": 0.6, "method": "keyword"}


# ── Main classifier ─────────────────────────────────────────────────

def classify_query(query: str, session_papers: Optional[list] = None) -> dict:
    """
    Classify a user query into an intent and return routing info.

    Args:
        query: The user's query string
        session_papers: Optional list of paper metadata for context

    Returns:
        Dict with:
        - intent: classified intent string
        - confidence: confidence score (0.0-1.0)
        - needs_deep_analysis: bool
        - routing: Laya routing metadata (which checkpoint was used)
        - method: "laya" or "keyword" fallback
    """
    if not query or not query.strip():
        return {"intent": "answer_question", "confidence": 0.0, "method": "none"}

    router = get_router()

    if router is None:
        result = keyword_classify(query)
        result["needs_deep_analysis"] = False
        result["routing"] = None
        return result

    # Build state from query + optional paper context
    state = {"query": query}
    if session_papers:
        state["papers"] = [
            {"paper_id": p.get("paper_id", "unknown"), "title": p.get("title", "")}
            for p in session_papers[:5]
        ]

    try:
        res = router.predict(state, INTENT_QUESTIONS)

        intent = res["answers"]["intent"]["choice"]
        confidence = res["answers"]["confidence"]["score"]  # expected ordinal value
        # Normalize confidence to 0-1
        confidence_norm = min(1.0, max(0.0, float(confidence) / 2.0))

        deep = res["answers"]["needs_deep_analysis"]["noul"]
        deep_prob = float(deep) if deep is not None else 0.5

        return {
            "intent": intent,
            "confidence": confidence_norm,
            "needs_deep_analysis": deep_prob > 0.5,
            "routing": res.get("routing", {}),
            "method": "laya",
        }

    except Exception as e:
        print(f"Laya classify failed, using keyword fallback: {e}")
        result = keyword_classify(query)
        result["needs_deep_analysis"] = False
        result["routing"] = None
        return result


def route_intent(intent: str) -> dict:
    """
    Map an intent to the pipeline that should handle it.

    Args:
        intent: The classified intent string

    Returns:
        Dict with pipeline info:
        - pipeline: which pipeline handles this intent
        - worker: which worker type handles it
        - endpoint: API endpoint to call
        - async: whether the task is async (Celery)
    """
    routes = {
        "compare_papers": {
            "pipeline": "langgraph",
            "worker": "agent",
            "endpoint": "/agent/analyze",
            "async": False,
            "description": "Multi-agent paper comparison pipeline",
        },
        "extract_method": {
            "pipeline": "celery",
            "worker": "ingestion",
            "endpoint": "/tasks/ingest/{session_id}",
            "async": True,
            "description": "Async methodology extraction worker",
        },
        "summarize": {
            "pipeline": "celery",
            "worker": "report",
            "endpoint": "/tasks/report/{session_id}",
            "async": True,
            "description": "Async report generation worker",
        },
        "evaluate_rag": {
            "pipeline": "evaluation",
            "worker": "evaluation",
            "endpoint": "/evaluate/{session_id}",
            "async": False,
            "description": "RAG quality evaluation pipeline",
        },
        "answer_question": {
            "pipeline": "rag",
            "worker": "retrieval+llm",
            "endpoint": "/chunk/{session_id}/{index}",
            "async": False,
            "description": "Direct RAG Q&A over papers",
        },
    }

    return routes.get(intent, routes["answer_question"])


if __name__ == "__main__":
    # Demo
    test_queries = [
        "Compare the methodologies of these papers",
        "What is the main contribution of paper 1?",
        "Summarize the key findings",
        "Evaluate the quality of retrieval",
        "How does the transformer architecture work?",
    ]

    print("=" * 60)
    print("Laya Intent Classifier Demo")
    print("=" * 60)

    for q in test_queries:
        print(f"\nQuery: {q}")
        result = classify_query(q)
        print(f"  Intent:    {result['intent']}")
        print(f"  Confidence: {result['confidence']:.2f}")
        print(f"  Deep:      {result['needs_deep_analysis']}")
        print(f"  Method:    {result['method']}")
        routing = route_intent(result['intent'])
        print(f"  Pipeline:  {routing['pipeline']}")
