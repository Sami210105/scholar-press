"""
MCP server exposing the research-paper-analyser retrieval / comparison /
methodology capabilities as tools callable from Claude, Cursor, or any
MCP client.

Transports
----------
stdio (default)   python mcp_server.py
                  -- configured in Claude/Cursor as a stdio server
streamable-http   python mcp_server.py --http
                  -- for remote / multi-client deployments

The tools reuse the exact same session-isolated FAISS index and LLM
pipeline as the REST API (report.py), so a session uploaded through
POST /upload/{session_id} is immediately usable from an MCP client.

Tools
-----
list_sessions          - discover sessions (needed to get a valid session_id)
index_papers           - build/rebuild the session index from uploaded PDFs
retrieve_chunks        - semantic search over one session's chunks
compare_papers         - two-step LLM comparison of every paper in a session
extract_methodology    - methodology + Mermaid flowchart for a single paper
"""

import argparse
import json
import os
import sys
import traceback

# Run from the backend directory regardless of how the client spawns us:
# MCP clients launch stdio servers with an arbitrary cwd.
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)
os.chdir(BACKEND_DIR)

# stdout IS the JSON-RPC channel for the stdio transport, and the pipeline
# (report.py, comparator.py, extractor.py) logs with plain print(). One stray
# line on the wire corrupts the stream and kills the client's parser.
#
# Pointing sys.stdout straight at stderr would NOT work: mcp.server.stdio
# passes sys.stdout into _claim_fd and requires buffer.fileno() == 1 to claim
# the wire — fail that check and the protocol is served from stderr instead,
# so the client never sees a response. This wrapper keeps the real fd-1 buffer
# (so the claim succeeds, and in the fallback path frames still reach the
# client) while routing every log write to stderr, the channel MCP reserves
# for server logs. Correct in both the diverted-fd and in-place code paths.
if "--http" not in sys.argv:
    class _LogOnlyStdout:
        """sys.stdout stand-in: transport keeps fd 1, logs go to stderr."""

        def __init__(self, real):
            self._real = real

        @property
        def buffer(self):
            return self._real.buffer

        def fileno(self):
            return self._real.fileno()

        def write(self, s):
            return sys.stderr.write(s)

        def flush(self):
            sys.stderr.flush()

        def isatty(self):
            return False

        def __getattr__(self, name):
            return getattr(sys.stderr, name)

    sys.stdout = _LogOnlyStdout(sys.stdout)

from mcp.server.mcpserver import MCPServer

server = MCPServer(
    name="research-paper-analyser",
    instructions=(
        "Analyses research papers. Sessions are 8-character ids created by "
        "uploading PDFs; call list_sessions to discover them or "
        "index_papers to (re)build a session's index. All tools operate on "
        "one session at a time - results never mix across sessions."
    ),
)


# ── shared helpers ─────────────────────────────────────────────────

def _load_index(session_id: str):
    """Load a session's FAISS index + chunks, building it if missing.

    Import is deferred so `list_sessions` stays fast: report.py pulls in
    sentence-transformers/faiss, which costs seconds at startup.
    """
    from report import get_session_paths, load_session_index

    paths = get_session_paths(session_id)
    if not os.path.exists(paths["index"]):
        return None, None
    return load_session_index(session_id)


def _require_session(session_id: str) -> str:
    from report import get_session_paths

    if not session_id or not os.path.isdir(os.path.join("sessions", session_id)):
        raise ValueError(
            f"Unknown session '{session_id}'. Call list_sessions to see valid ids."
        )
    return session_id


def _tool_error(e: Exception) -> str:
    """Format an exception for an MCP client (never a bare traceback)."""
    traceback.print_exc()
    if isinstance(e, ValueError):
        return str(e)
    return f"{type(e).__name__}: {e}"


# ── tools ──────────────────────────────────────────────────────────

@server.tool()
def list_sessions() -> dict:
    """List every session with its paper count, chunk count, and whether
    its search index is built. Use a returned session_id with the other tools."""
    from report import SESSIONS_DIR, get_session_paths

    sessions = []
    for name in sorted(os.listdir(SESSIONS_DIR)):
        base = os.path.join(SESSIONS_DIR, name)
        if not os.path.isdir(base):
            continue
        papers_dir = get_session_paths(name)["papers"]
        pdfs = [f for f in os.listdir(papers_dir)] if os.path.isdir(papers_dir) else []
        paths = get_session_paths(name)
        sessions.append({
            "session_id": name,
            "papers": len(pdfs),
            "index_built": os.path.exists(paths["index"]),
        })
    return {"count": len(sessions), "sessions": sessions}


@server.tool()
def index_papers(session_id: str) -> dict:
    """Load, chunk, embed and index every PDF in a session (FAISS, session
    isolated). Required once before retrieve_chunks. Returns timing so
    throughput can be measured."""
    import time

    try:
        _require_session(session_id)
        t0 = time.time()
        from report import build_session_index

        index, chunks = build_session_index(session_id)
        elapsed = time.time() - t0
        return {
            "session_id": session_id,
            "chunks": len(chunks),
            "papers": len({c["paper_id"] for c in chunks}),
            "index_dimension": index.d,
            "seconds": round(elapsed, 2),
            "chunks_per_second": round(len(chunks) / elapsed, 1) if elapsed else None,
        }
    except Exception as e:
        return {"error": _tool_error(e)}


@server.tool()
def retrieve_chunks(session_id: str, query: str, k_per_paper: int = 3) -> dict:
    """Semantic search across one session's papers. Returns up to k_per_paper
    chunks per paper, balanced so no single paper floods the results."""
    try:
        _require_session(session_id)
        index, chunks = _load_index(session_id)
        if index is None:
            return {"error": (
                f"No index for session '{session_id}' - call index_papers first."
            )}

        from retrieval.retriever import retrieve_balanced

        results = retrieve_balanced(query, index, chunks, k_per_paper=k_per_paper)
        return {
            "session_id": session_id,
            "query": query,
            "chunks_returned": len(results),
            "results": [
                {
                    "paper_id": c["paper_id"],
                    "chunk_index": c.get("chunk_index"),
                    "text": c["text"],
                }
                for c in results
            ],
        }
    except Exception as e:
        return {"error": _tool_error(e)}


@server.tool()
def compare_papers(session_id: str, question: str = "Compare these research papers") -> dict:
    """LLM comparison of every paper in a session: summarizes each paper
    first, then compares the summaries (keeps the prompt inside the LLM's
    token budget). Slow for large sessions - one LLM call per paper."""
    try:
        _require_session(session_id)
        index, chunks = _load_index(session_id)
        if index is None:
            return {"error": (
                f"No index for session '{session_id}' - call index_papers first."
            )}

        import time
        from retrieval.retriever import retrieve_multi_query
        from llm.comparator import compare_papers as _compare

        retrieved = retrieve_multi_query(index, chunks, k_per_paper=2)
        t0 = time.time()
        result = _compare(retrieved)
        return {
            "session_id": session_id,
            "question": question,
            "papers_compared": len({c["paper_id"] for c in retrieved}),
            "seconds": round(time.time() - t0, 2),
            "comparison": result,
        }
    except Exception as e:
        return {"error": _tool_error(e)}


@server.tool()
def extract_methodology(session_id: str, paper_id: str) -> dict:
    """Extract a single paper's methodology as structured JSON plus a
    Mermaid flowchart of its steps."""
    try:
        _require_session(session_id)
        index, chunks = _load_index(session_id)
        if index is None:
            return {"error": (
                f"No index for session '{session_id}' - call index_papers first."
            )}

        import time
        from report import extract_methodology_for_paper

        t0 = time.time()
        methodology, flowchart = extract_methodology_for_paper(paper_id, index, chunks)
        return {
            "session_id": session_id,
            "paper_id": paper_id,
            "seconds": round(time.time() - t0, 2),
            "methodology": methodology,
            "flowchart": flowchart["mermaid"],
        }
    except Exception as e:
        return {"error": _tool_error(e)}


# ── entrypoint ─────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="research-paper-analyser MCP server")
    parser.add_argument(
        "--http",
        action="store_true",
        help="serve streamable-http on :8001 instead of stdio",
    )
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    if args.http:
        server.run(
            transport="streamable-http",
            host="127.0.0.1",
            port=args.port,
            endpoint_path="/mcp",
        )
    else:
        server.run(transport="stdio")
