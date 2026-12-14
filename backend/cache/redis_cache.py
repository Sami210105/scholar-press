"""
Celery task queue + Redis caching for the Research Paper Analyser.

Provides:
- Async ingestion pipeline (PDF loading, chunking, embedding, indexing)
- Async LLM calls with Redis response caching
- Task status tracking for polling
"""

import os
import json
import hashlib
from typing import Optional
from dotenv import load_dotenv
from filelock import Timeout

load_dotenv()

# Celery configuration
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "redis://localhost:6379/0")

# Redis cache configuration
REDIS_HOST = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))
REDIS_DB = int(os.environ.get("REDIS_DB", "1"))
REDIS_CACHE_TTL = int(os.environ.get("REDIS_CACHE_TTL", "3600"))  # 1 hour default

try:
    from celery import Celery
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry
    CELERY_AVAILABLE = True
except ImportError:
    CELERY_AVAILABLE = False

# Initialize Celery app (if available)
if CELERY_AVAILABLE:
    celery_app = Celery(
        "research_paper_analyser",
        broker=CELERY_BROKER_URL,
        backend=CELERY_RESULT_BACKEND,
    )

    celery_app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        task_time_limit=600,  # 10 minutes max per task
        worker_prefetch_multiplier=1,
    )
else:
    celery_app = None

def _redis_client():
    """Build a Redis client with fail-fast connection settings.

    redis-py's default Retry(ExponentialBackoff(), 3) re-attempts the connect,
    which silently multiplies socket_connect_timeout: a configured 2s becomes
    ~48s against a down server. Disabling the retry makes the timeout mean what
    it says. (The remaining ~4s is localhost resolving to both IPv4 and IPv6;
    redis-py 8.x no longer exposes a `family` kwarg to pin the address family.)
    Measured against a down Redis: default client 47.8s, this ~4s.
    """
    # redis-py 8.x dropped the `family` kwarg, so pinning AF_INET is done by
    # name: "localhost" resolves to ::1 and 127.0.0.1, and an unreachable one
    # burns socket_connect_timeout twice (4s total). Real hostnames (docker's
    # "redis", an IP, a DNS name) pass through untouched.
    host = "127.0.0.1" if REDIS_HOST == "localhost" else REDIS_HOST
    return Redis(
        host=host,
        port=REDIS_PORT,
        db=REDIS_DB,
        decode_responses=True,
        socket_timeout=2,
        socket_connect_timeout=2,
        retry=Retry(NoBackoff(), 0),
        retry_on_timeout=False,
    )


# Initialize Redis client (if available)
redis_client = None
if CELERY_AVAILABLE:
    try:
        redis_client = _redis_client()
        redis_client.ping()
        print("Redis connection established")
    except Exception as e:
        print(f"Redis not available, using in-memory cache fallback: {e}")
        redis_client = None


# CELERY_AVAILABLE only means "celery is installed". Publishing a task to an
# unreachable broker blocks on kombu's connect/retry loop (~60s+) instead of
# failing fast, so task registration is additionally gated on the broker
# actually responding. Broker and cache share REDIS_HOST/REDIS_PORT, so a
# successful ping above means the broker is reachable.
def broker_reachable() -> bool:
    """True if the Celery broker answers within the socket timeout."""
    if not CELERY_AVAILABLE:
        return False
    try:
        (redis_client or _redis_client()).ping()
        return True
    except Exception:
        return False




# In-memory cache fallback (when Redis is not available)
import threading
import time as _time

class InMemoryCache:
    """Simple thread-safe in-memory cache with TTL, used when Redis is unavailable."""

    def __init__(self):
        self._store = {}
        self._lock = threading.Lock()
        self._cleanup_interval = 60  # seconds
        self._last_cleanup = _time.time()

    def _cleanup_expired(self):
        now = _time.time()
        if now - self._last_cleanup > self._cleanup_interval:
            with self._lock:
                expired = [k for k, v in self._store.items() if v[1] < now]
                for k in expired:
                    del self._store[k]
            self._last_cleanup = now

    def get(self, key):
        self._cleanup_expired()
        with self._lock:
            item = self._store.get(key)
            if item and item[1] > _time.time():
                return item[0]
            if item:
                del self._store[key]
            return None

    def setex(self, key, ttl, value):
        self._cleanup_expired()
        with self._lock:
            self._store[key] = (value, _time.time() + ttl)

    def set(self, key, value):
        self.setex(key, REDIS_CACHE_TTL, value)

    def delete(self, key):
        with self._lock:
            self._store.pop(key, None)

    def flushall(self):
        with self._lock:
            self._store.clear()


# In-memory fallback instance
_memory_cache = InMemoryCache()


def get_cache_key(prompt: str, model: str, temperature: float, json_mode: bool) -> str:
    """Generate a cache key for an LLM call."""
    key_data = f"{prompt}|{model}|{temperature}|{json_mode}"
    return f"llm_cache:{hashlib.md5(key_data.encode()).hexdigest()}"


def get_cached_response(cache_key: str) -> Optional[str]:
    """Get a cached LLM response (Redis or in-memory fallback)."""
    client = redis_client or _memory_cache
    try:
        cached = client.get(cache_key)
        if cached:
            return cached
    except Exception as e:
        print(f"Cache get error: {e}")
    return None


def set_cached_response(cache_key: str, response: str, ttl: int = None):
    """Cache an LLM response (Redis or in-memory fallback)."""
    client = redis_client or _memory_cache
    try:
        ttl = ttl or REDIS_CACHE_TTL
        client.setex(cache_key, ttl, response)
    except Exception as e:
        print(f"Cache set error: {e}")


def call_llm_with_cache(
    messages: list[dict],
    model: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 1024,
    json_mode: bool = False,
    use_cache: bool = False,
) -> str:
    """
    Call LLM with Redis caching.

    Args:
        messages: List of message dicts
        model: Model name
        temperature: Sampling temperature
        max_tokens: Max output tokens
        json_mode: JSON output mode
        use_cache: Whether to use caching

    Returns:
        LLM response text
    """
    # Route through the provider layer (groq/ollama/gemini + fallback) rather
    # than langchain_client directly, so caching and provider selection compose.
    from llm.provider import call_llm

    # Generate cache key
    prompt_text = json.dumps(messages, sort_keys=True)
    cache_key = get_cache_key(prompt_text, model or "default", temperature, json_mode)

    # Check cache
    if use_cache:
        cached = get_cached_response(cache_key)
        if cached:
            print("  [cache hit]")
            return cached

    # Call LLM
    response = call_llm(messages, model=model, temperature=temperature, max_tokens=max_tokens, json_mode=json_mode)

    # Session-derived calls use the default bypass so deletion has no shared cache to purge.
    if use_cache and response:
        set_cached_response(cache_key, response)

    return response


# Celery tasks
# Always registered when celery is installed - the worker imports this module
# and discovers tasks by name; gating registration here would leave a worker
# with an empty task set. Reachability is enforced at the publish site
# (main.py /tasks/*) instead, so a down broker fails fast there.
if CELERY_AVAILABLE:
    @celery_app.task(bind=True, autoretry_for=(Timeout,), retry_backoff=True, max_retries=10, name="tasks.ingest_papers")
    def ingest_papers_task(self, session_id: str, paper_object_keys: Optional[list[str]] = None):
        """Index the current paper snapshot using the synchronous pipeline."""
        from report import build_session_index
        from session_access import session_lock
        from store import postgres_store

        with session_lock(session_id):
            session = postgres_store.get_session(session_id)
            if not session or session["status"] == "deleting":
                return {"status": "error", "error": "Session no longer exists"}
            self.update_state(state="PROGRESS", meta={"step": "indexing", "progress": 30})
            _, chunks = build_session_index(session_id)
            return {"status": "success", "chunks": len(chunks)}

    @celery_app.task(bind=True, autoretry_for=(Timeout,), retry_backoff=True, max_retries=10, name="tasks.generate_report")
    def generate_report_task(self, session_id: str):
        """Use the same report and citations as the browser workflow."""
        from report import generate_report
        from session_access import session_lock
        from store import postgres_store

        with session_lock(session_id):
            session = postgres_store.get_session(session_id)
            if not session or session["status"] == "deleting":
                return {"status": "error", "error": "Session no longer exists"}
            self.update_state(state="PROGRESS", meta={"step": "analyzing", "progress": 30})
            report, chunks = generate_report(session_id)
            postgres_store.save_task_report(self.request.id, session_id, report)
            return {"status": "success", "total_chunks": len(chunks), "report_ready": True}


def get_task_status(task_id: str) -> dict:
    """Get the status of a Celery task."""
    if not CELERY_AVAILABLE:
        return {"status": "error", "message": "Celery not available"}
    if not broker_reachable():
        # AsyncResult queries the result backend; against a down broker/Redis
        # this blocks on the same connect/retry loop as .delay().
        return {"status": "error", "message": "Celery broker not reachable"}

    task = celery_app.AsyncResult(task_id)

    if task.state == "PENDING":
        return {"status": "pending"}
    elif task.state == "PROGRESS":
        return {"status": "progress", **task.info}
    elif task.state == "SUCCESS":
        # Check if result contains error
        result = task.result
        if isinstance(result, dict) and result.get("status") == "error":
            return {"status": "error", "error": result.get("error")}
        return {"status": "success", "result": result}
    elif task.state == "FAILURE":
        # task.info is the exception instance; get its string representation
        try:
            error_msg = str(task.info)
        except Exception:
            error_msg = f"{type(task.info).__name__}: {task.info}"
        return {"status": "failure", "error": error_msg}
    else:
        return {"status": task.state}
