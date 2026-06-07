"""Small OpenAI-compatible LLM client with graceful local fallback."""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from typing import Any


class LLMUnavailable(RuntimeError):
    pass


def _load_env_file() -> None:
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()


def llm_enabled() -> bool:
    return bool(os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"))


def chat_json(system: str, user: str, *, temperature: float = 0.2, timeout: float | None = None) -> dict[str, Any]:
    """Call an OpenAI-compatible chat completions endpoint and parse JSON content."""
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise LLMUnavailable("LLM_API_KEY or OPENAI_API_KEY is not configured")

    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": temperature,
        "max_tokens": int(os.getenv("LLM_MAX_TOKENS", "800")),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "response_format": {"type": "json_object"},
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    context = None
    if os.getenv("LLM_INSECURE_SKIP_VERIFY", "").lower() in ("1", "true", "yes"):
        context = ssl._create_unverified_context()
    else:
        try:
            import certifi
            context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            context = ssl.create_default_context()

    try:
        request_timeout = timeout if timeout is not None else float(os.getenv("LLM_TIMEOUT", "20"))
        with urllib.request.urlopen(request, timeout=request_timeout, context=context) as response:
            raw = response.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise LLMUnavailable(str(exc)) from exc

    data = json.loads(raw)
    content = data["choices"][0]["message"]["content"]
    if isinstance(content, dict):
        return content
    return json.loads(content)
