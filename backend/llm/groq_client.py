import os
import time
import requests
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

DEFAULT_MODEL = "openai/gpt-oss-120b"

# Rate-limit retry configuration
MAX_RETRIES = 3
RETRY_BASE_DELAY = 2  # seconds
RATE_LIMIT_STATUS = 429


def call_groq(
    messages: list[dict],
    model: str = DEFAULT_MODEL,
    temperature: float=0.3,
    max_tokens: int=1024,
    json_mode: bool = False,
    max_retries: int = MAX_RETRIES,
) -> str:
    """
    Send a chat-completion request to Groq and return the model's text reply.
    Automatically retries on rate-limit (429) errors with exponential backoff.

    Args:
        messages: List of message dicts
        model: Model name
        temperature: Sampling temperature
        max_tokens: Max output tokens
        json_mode: Whether to request JSON output
        max_retries: Maximum number of retries on rate limit

    Returns:
        LLM response text
    """
    if not GROQ_API_KEY:
        raise ValueError(
            "GROQ_API_KEY not found. Make sure it's set in your .env file "
            "as GROQ_API_KEY=your_key_here"
        )

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    last_error = None
    for attempt in range(max_retries):
        response = requests.post(GROQ_API_URL, headers=headers, json=payload, timeout=60)

        if response.status_code == 200:
            data = response.json()
            return data["choices"][0]["message"]["content"]
        
        # Handle rate limiting with exponential backoff
        if response.status_code == RATE_LIMIT_STATUS:
            last_error = RuntimeError(f"Groq API rate limit: {response.text}")
            if attempt < max_retries - 1:
                delay = RETRY_BASE_DELAY * (2 ** attempt)
                print(f"  Rate limited, retrying in {delay}s (attempt {attempt + 1}/{max_retries})...")
                time.sleep(delay)
                continue
        
        # Non-retryable error
        raise RuntimeError(
            f"Groq API error {response.status_code}: {response.text}"
        )

    # All retries exhausted
    raise last_error or RuntimeError("Groq API: max retries exhausted")