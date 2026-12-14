"""Provider-aware LLM dispatch.

Historically `comparator.py` and `extractor.py` did:

    from llm.ollama_client import call_ollama as call_groq   # <-- the lie

so every "groq" call actually went to a local Ollama at localhost:11434. That
was both slow (124.9s measured for one comparison JSON vs 2.4s on Groq) and
fatal in Docker, where localhost is the *container*, not the host: the call
dies with ConnectionRefused and the whole report 500s.

This module makes the provider explicit and gives every call a fallback chain.

    LLM_PROVIDER=auto    (default) groq when GROQ_API_KEY is set, else ollama
    LLM_PROVIDER=groq    Groq only — raise if the key is missing
    LLM_PROVIDER=ollama  local Ollama only (needs OLLAMA_HOST reachable)
    LLM_PROVIDER=gemini  Google Gemini only

OLLAMA_HOST defaults to http://localhost:11434; in Docker set it to
http://host.docker.internal:11434 to reach the host daemon.
"""

import os
import time

from dotenv import load_dotenv

load_dotenv()

GROQ_RETRY_ATTEMPTS = 4
GROQ_RETRY_BASE_DELAY = 2.0  # seconds; doubles each attempt


def _provider() -> str:
    return os.environ.get("LLM_PROVIDER", "auto").strip().lower()


def _ollama_url() -> str:
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    return f"{host}/api/chat"


def _resolve() -> str:
    choice = _provider()
    if choice != "auto":
        return choice
    if os.environ.get("GROQ_API_KEY"):
        return "groq"
    return "ollama"


def _call_groq(messages, model=None, temperature=0.3, max_tokens=2048,
               json_mode=False, **kwargs) -> str:
    """Groq with exponential backoff on 429 — the free tier is 8000 TPM and
    a 50-paper run will hit it."""
    from llm.groq_client import call_groq
    return call_groq(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        json_mode=json_mode,
        max_retries=GROQ_RETRY_ATTEMPTS,
    )


def _call_ollama(messages, model=None, temperature=0.3, max_tokens=2048,
                 json_mode=False, **kwargs) -> str:
    import requests

    payload = {
        "model": model or os.environ.get("OLLAMA_MODEL", "llama3.2"),
        "messages": messages,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": max_tokens},
    }
    if json_mode:
        payload["format"] = "json"

    response = requests.post(_ollama_url(), json=payload, timeout=1000)
    if response.status_code != 200:
        raise RuntimeError(f"Ollama error {response.status_code}: {response.text}")
    return response.json()["message"]["content"]


def _call_gemini(messages, model=None, temperature=0.3, max_tokens=2048,
                 json_mode=False, **kwargs) -> str:
    from llm.gemini_client import call_gemini
    return call_gemini(messages, temperature=temperature, max_tokens=max_tokens)


_DISPATCH = {
    "groq": _call_groq,
    "ollama": _call_ollama,
    "gemini": _call_gemini,
}


def call_llm(messages, json_mode=False, max_tokens=2048, **kwargs) -> str:
    """Call the configured provider, falling back along the chain on failure.

    Fallback order when LLM_PROVIDER=auto: groq -> ollama -> gemini, skipping
    anything that isn't configured. A provider explicitly named via
    LLM_PROVIDER is NOT fallen back from — if you ask for groq and groq is
    down, you want the error, not a silent slower answer.
    """
    primary = _resolve()
    if primary not in _DISPATCH:
        raise ValueError(
            f"Unknown LLM_PROVIDER '{primary}'. Use one of: auto, "
            f"{', '.join(sorted(_DISPATCH))}"
        )

    auto = _provider() == "auto"
    chain = [primary]
    if auto:
        chain += [p for p in ("ollama", "gemini") if p != primary]

    errors = []
    for name in chain:
        if name == "groq" and not os.environ.get("GROQ_API_KEY"):
            errors.append("groq: GROQ_API_KEY not set")
            continue
        if name == "ollama" and os.environ.get("REQUIRE_REACHABLE_OLLAMA") == "0":
            pass  # still attempt; reachability is discovered by the request
        try:
            started = time.time()
            result = _DISPATCH[name](
                messages,
                json_mode=json_mode,
                max_tokens=max_tokens,
                **kwargs,
            )
            elapsed = time.time() - started
            if elapsed > 1.0:
                print(f"  [llm] {name} ok in {elapsed:.1f}s")
            return result
        except Exception as exc:  # noqa: BLE001 — report every cause on failure
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
            if not auto:
                break
            print(f"  [llm] {name} failed, trying next: {type(exc).__name__}")

    raise RuntimeError("All LLM providers failed -> " + " | ".join(errors))


def active_provider() -> str:
    """Which provider a call would use right now (for /health and diagnostics)."""
    return _resolve()
