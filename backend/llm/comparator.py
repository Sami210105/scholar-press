import json
import random
from langchain_core.messages import HumanMessage, SystemMessage
# The historical import here was `from llm.ollama_client import call_ollama as
# call_groq` — every "groq" call actually hit local Ollama (124.9s/call; 2.4s
# on Groq) and 500'd inside Docker, where localhost is the container. Use the
# provider layer instead: explicit provider, fallback chain, 429 backoff.
from llm.provider import call_llm as call_groq
from cache import call_llm_with_cache
from llm.prompts import build_comparison_prompt, build_synthesis_prompt

LANGCHAIN_AVAILABLE = True


def cached_call_groq(messages, json_mode=False, max_tokens=2048, **kwargs):
    """Call Groq with Redis caching if available."""
    return call_llm_with_cache(messages, json_mode=json_mode, max_tokens=max_tokens, **kwargs)


def format_chunks_for_prompt(chunks):
    formatted = ""
    for chunk in chunks:
        aspect = chunk.get("aspect", "general")
        chunk_index = chunk.get("chunk_index", "?")
        formatted += f"\n--- From paper: {chunk['paper_id']} [{aspect}] [chunk_index: {chunk_index}] ---\n"
        formatted += chunk["text"] + "\n"
    return formatted


def summarize_paper(paper_id, paper_chunks):
    """Generate a concise summary of a single paper to reduce token usage."""
    from llm.provider import call_llm

    chunk_text = "\n\n".join([c["text"] for c in paper_chunks[:15]])

    messages = [
        {"role": "system", "content": "You are a research paper analyst. Provide a concise summary."},
        {"role": "user", "content": f"Summarize this paper in 2-3 sentences, focusing on methodology, datasets, results, and limitations:\n\n{chunk_text}"}
    ]

    response = call_llm(messages, temperature=0.1, max_tokens=500)
    return response


def compare_papers(chunks):
    """
    Compare papers using a two-step approach:
    1. Summarize each paper individually (reduces token usage)
    2. Compare the summaries (fits within Groq's TPM limit)
    """
    # Group chunks by paper
    paper_chunks = {}
    for c in chunks:
        pid = c.get("paper_id", "unknown")
        if pid not in paper_chunks:
            paper_chunks[pid] = []
        paper_chunks[pid].append(c)

    # Step 1: Summarize each paper
    summaries = {}
    for pid, pchunks in paper_chunks.items():
        print(f"  Summarizing {pid}...")
        summaries[pid] = summarize_paper(pid, pchunks)

    # Step 2: Compare summaries
    summary_text = "\n\n".join([f"### {pid}\n{summary}" for pid, summary in summaries.items()])

    messages = [
        {
            "role": "system",
            "content": build_comparison_prompt()
        },
        {
            "role": "user",
            "content": f"Here are the paper summaries to compare:\n{summary_text}"
        }
    ]

    raw_response = cached_call_groq(messages, json_mode=True, max_tokens=2048)
    parsed = json.loads(raw_response)
    return parsed


def compare_group(chunks):
    return compare_papers(chunks)


def synthesize_comparisons(group_results):
    combined = json.dumps(group_results, indent=2)

    messages = [
        {
            "role": "system",
            "content": build_synthesis_prompt()
        },
        {
            "role": "user",
            "content": f"Here are the group comparison results to synthesize:\n{combined}"
        }
    ]

    raw_response = cached_call_groq(messages, json_mode=True, max_tokens=4096)
    parsed = json.loads(raw_response)
    return parsed


def compare_papers_hierarchical(chunks, threshold=5, group_size=5):
    paper_ids = list(set(c["paper_id"] for c in chunks))
    total_papers = len(paper_ids)

    if total_papers <= threshold:
        print(f"  {total_papers} papers — using simple comparison")
        return compare_papers(chunks)

    print(f"  {total_papers} papers — using hierarchical comparison")

    random.shuffle(paper_ids)

    groups = [
        paper_ids[i:i + group_size]
        for i in range(0, total_papers, group_size)
    ]
    print(f"  Split into {len(groups)} groups of up to {group_size} papers each")

    group_results = []
    for i, group in enumerate(groups):
        print(f"  Comparing group {i+1}/{len(groups)}: {group}")
        group_chunks = [c for c in chunks if c["paper_id"] in group]
        result = compare_group(group_chunks)
        group_results.append(result)

    print("  Synthesizing group results...")
    final = synthesize_comparisons(group_results)
    return final


if __name__ == "__main__":
    import sys
    sys.path.append("..")
    from retrieval.retriever import load_index, retrieve_balanced

    index, chunks = load_index()
    query = "What methods and techniques are used?"
    retrieved = retrieve_balanced(query, index, chunks, k_per_paper=3)

    print("Running comparison...\n")
    result = compare_papers_hierarchical(retrieved)
    print(json.dumps(result, indent=2))