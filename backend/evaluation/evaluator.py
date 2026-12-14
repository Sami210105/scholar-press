"""
Simple RAG Evaluation Module for the Research Paper Analyser.

Evaluates the existing RAG pipeline using LLM-as-judge approach with Groq.
Metrics: faithfulness, answer relevancy, context precision, context recall.
"""

import json
import os
from typing import Optional, List, Dict, Any
from dotenv import load_dotenv

# Load .env from the backend directory (parent of evaluation/)
_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(_BACKEND_DIR, ".env"))
load_dotenv(os.path.join(os.getcwd(), ".env"))

if not os.environ.get("GROQ_API_KEY"):
    for _env_path in [os.path.join(_BACKEND_DIR, ".env"), os.path.join(os.getcwd(), ".env")]:
        if os.path.exists(_env_path):
            with open(_env_path) as _f:
                for _line in _f:
                    _line = _line.strip()
                    if _line.startswith("GROQ_API_KEY="):
                        os.environ["GROQ_API_KEY"] = _line.split("=", 1)[1].strip()
                        break
            if os.environ.get("GROQ_API_KEY"):
                break

from report import build_session_index
from retrieval.qdrant_retriever import retrieve_balanced, retrieve_qdrant, collection_exists
from llm.provider import call_llm

# Evaluation prompt templates
FAITHFULNESS_PROMPT = """You are an evaluator. Given a question, an answer, and the source contexts, determine if the answer is faithful to the provided contexts.

Question: {question}
Answer: {answer}
Contexts: {contexts}

Rate faithfulness on a scale of 0.0 to 1.0:
- 1.0: Answer is fully supported by contexts, no hallucination
- 0.5: Answer partially supported, minor unsupported claims
- 0.0: Answer contradicts contexts or is pure hallucination

Respond with ONLY a single number between 0.0 and 1.0. Example: 0.85"""

RELEVANCY_PROMPT = """You are an evaluator. Given a question and an answer, rate how relevant the answer is to the question.

Question: {question}
Answer: {answer}

Rate relevancy on a scale of 0.0 to 1.0:
- 1.0: Answer directly and completely addresses the question
- 0.5: Answer partially addresses the question
- 0.0: Answer is irrelevant to the question

Respond with ONLY a single number between 0.0 and 1.0. Example: 0.75"""

PRECISION_PROMPT = """You are an evaluator. Given a question and retrieved contexts, rate how precise the retrieval is (how many retrieved contexts are actually relevant to answering the question).

Question: {question}
Contexts: {contexts}

Rate precision on a scale of 0.0 to 1.0:
- 1.0: All contexts are highly relevant to the question
- 0.5: Some contexts are relevant, others are not
- 0.0: No contexts are relevant

Respond with ONLY a single number between 0.0 and 1.0. Example: 0.8"""

RECALL_PROMPT = """You are an evaluator. Given a question, retrieved contexts, and a ground truth answer, rate how well the retrieved contexts cover the information needed to answer the question.

Question: {question}
Ground Truth Answer: {ground_truth}
Retrieved Contexts: {contexts}

Rate recall on a scale of 0.0 to 1.0:
- 1.0: Retrieved contexts contain all information needed for ground truth answer
- 0.5: Retrieved contexts contain partial information needed
- 0.0: Retrieved contexts miss critical information

Respond with ONLY a single number between 0.0 and 1.0. Example: 0.9"""

EVALUATION_PROMPTS = {
    "faithfulness": FAITHFULNESS_PROMPT,
    "answer_relevancy": RELEVANCY_PROMPT,
    "context_precision": PRECISION_PROMPT,
    "context_recall": RECALL_PROMPT,
}


def _evaluate_metric(prompt_template: str, **kwargs) -> float:
    """Evaluate a single metric using LLM with retry on rate limit."""
    prompt = prompt_template.format(**kwargs)

    messages = [
        {"role": "system", "content": "You are an evaluation system. Your ONLY job is to output a single decimal number between 0.0 and 1.0. Do not ask questions. Do not explain. Output only the number."},
        {"role": "user", "content": prompt + "\n\nYour response must be a single decimal number like 0.75 or 0.5 or 1.0. Nothing else."},
    ]

    import time
    max_retries = 3
    for attempt in range(max_retries):
        try:
            # Use higher max_tokens to allow for reasoning + actual response
            from llm.provider import call_llm
            response = call_llm(messages, temperature=0, max_tokens=2000)
            score_text = response.strip()
            print(f"  Groq raw response: '{score_text}'")
            # Extract number from response
            import re
            match = re.search(r'(\d*\.?\d+)', score_text)
            if match:
                score = float(match.group(1))
                return max(0.0, min(1.0, score))
            print(f"Could not parse score from: '{score_text}'")
            return 0.0
        except Exception as e:
            if "rate_limit_exceeded" in str(e) or "429" in str(e):
                wait_time = (attempt + 1) * 5
                print(f"Rate limit hit, waiting {wait_time}s... (attempt {attempt + 1}/{max_retries})")
                time.sleep(wait_time)
                continue
            print(f"Evaluation error: {e}")
            return 0.0
    return 0.0


def evaluate_single_query(
    question: str,
    session_id: str,
    ground_truth: Optional[str] = None,
    k: int = 5,
) -> Dict[str, Any]:
    """Evaluate a single query through the full RAG pipeline using Qdrant."""
    # Check collection exists
    if not collection_exists(session_id):
        raise ValueError(f"No indexed papers found for session {session_id}")

    # Retrieve
    retrieved = retrieve_balanced(question, session_id, k_per_paper=max(1, k // 2))
    context_texts = [c["text"] for c in retrieved]

    # Generate answer
    context_block = "\n\n".join(
        f"[Context {i+1}] (paper: {c.get('paper_id', 'unknown')})\n{c['text']}"
        for i, c in enumerate(retrieved)
    )

    messages = [
        {
            "role": "system",
            "content": (
                "You are a research assistant. Answer the question using only "
                "the provided contexts. Be concise and factual. If the contexts "
                "don't contain the answer, say so."
            ),
        },
        {
            "role": "user",
            "content": f"Contexts:\n{context_block}\n\nQuestion: {question}",
        },
    ]

    answer = call_llm(messages, temperature=0.1, max_tokens=512)

    # Evaluate metrics
    contexts_str = "\n\n---\n\n".join(context_texts[:3])  # Truncate for prompt

    faithfulness = _evaluate_metric(
        FAITHFULNESS_PROMPT,
        question=question,
        answer=answer,
        contexts=contexts_str,
    )

    answer_relevancy = _evaluate_metric(
        RELEVANCY_PROMPT,
        question=question,
        answer=answer,
    )

    context_precision = _evaluate_metric(
        PRECISION_PROMPT,
        question=question,
        contexts=contexts_str,
    )

    context_recall = None
    if ground_truth:
        context_recall = _evaluate_metric(
            RECALL_PROMPT,
            question=question,
            ground_truth=ground_truth,
            contexts=contexts_str,
        )

    return {
        "question": question,
        "answer": answer,
        "retrieved_chunks": [
            {"paper_id": c.get("paper_id", "unknown"), "text": c["text"][:200]}
            for c in retrieved
        ],
        "scores": {
            "faithfulness": faithfulness,
            "answer_relevancy": answer_relevancy,
            "context_precision": context_precision,
            "context_recall": context_recall,
        },
    }


def evaluate_rag_pipeline(
    session_id: str,
    test_questions: List[Dict[str, str]],
    k: int = 5,
) -> Dict[str, Any]:
    """
    Evaluate the RAG pipeline for a session against a set of test questions.
    """
    # Check collection exists
    if not collection_exists(session_id):
        raise ValueError(f"No indexed papers found for session {session_id}. Upload and index papers first.")

    print(f"Evaluating RAG pipeline on {len(test_questions)} questions...")

    results = []
    for i, tq in enumerate(test_questions):
        print(f"  [{i+1}/{len(test_questions)}] {tq['question'][:60]}...")
        try:
            result = evaluate_single_query(
                question=tq["question"],
                session_id=session_id,
                ground_truth=tq.get("ground_truth"),
                k=k,
            )
            results.append(result)
            scores = result["scores"]
            recall_str = f"  recall={scores['context_recall']:.3f}" if scores['context_recall'] is not None else ''
            print(f"    faithfulness={scores['faithfulness']:.3f}  "
                  f"relevancy={scores['answer_relevancy']:.3f}  "
                  f"precision={scores['context_precision']:.3f}"
                  f"{recall_str}")
        except Exception as e:
            print(f"    ERROR: {e}")
            results.append({
                "question": tq["question"],
                "answer": None,
                "retrieved_chunks": [],
                "scores": {},
                "error": str(e),
            })

    # Aggregate
    valid = [r for r in results if r.get("scores") and "faithfulness" in r["scores"]]
    if valid:
        aggregate = {
            "faithfulness": sum(r["scores"]["faithfulness"] for r in valid) / len(valid),
            "answer_relevancy": sum(r["scores"]["answer_relevancy"] for r in valid) / len(valid),
            "context_precision": sum(r["scores"]["context_precision"] for r in valid) / len(valid),
        }
        recalls = [r["scores"]["context_recall"] for r in valid if r["scores"]["context_recall"] is not None]
        if recalls:
            aggregate["context_recall"] = sum(recalls) / len(recalls)
    else:
        aggregate = {}

    return {
        "session_id": session_id,
        "num_questions": len(test_questions),
        "num_evaluated": len(valid),
        "aggregate_scores": aggregate,
        "per_query_results": results,
    }


def save_evaluation_results(results: Dict[str, Any], output_dir: str = "evaluation_results") -> str:
    """Save evaluation results to a JSON file."""
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, f"{results['session_id']}_eval.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\nResults saved to {path}")
    return path


EXAMPLE_TEST_SET = [
    {
        "question": "What is the main methodology used in the first music generation paper?",
        "ground_truth": "The paper proposes a transformer-based architecture for music generation using MIDI representations.",
    },
    {
        "question": "What datasets were used for evaluation?",
        "ground_truth": "The authors used the Lakh MIDI dataset and the Nottingham dataset for training and evaluation.",
    },
    {
        "question": "What are the key limitations mentioned?",
        "ground_truth": "The model struggles with long-term structure and requires significant computational resources for training.",
    },
]


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m evaluation.evaluator <session_id> [test_set_json]")
        sys.exit(1)

    session_id = sys.argv[1]
    test_set = EXAMPLE_TEST_SET
    if len(sys.argv) > 2:
        with open(sys.argv[2], "r", encoding="utf-8") as f:
            test_set = json.load(f)

    results = evaluate_rag_pipeline(session_id, test_set)
    save_evaluation_results(results)

    print("\n" + "=" * 50)
    print("AGGREGATE SCORES")
    print("=" * 50)
    for metric, score in results["aggregate_scores"].items():
        print(f"  {metric:20s}: {score:.3f}")