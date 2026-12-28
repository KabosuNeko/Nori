"""Calls to OpenRouter and DeepSeek: keys, retries, cost.

A run never switches provider by itself: another host changes the wording mid-book.
"""

from __future__ import annotations

import datetime
import json
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Provider:
    label: str
    url: str
    default_model: str
    key_name: str
    key_page: str
    chunk_words: int  # source words per request
    max_answer: int  # tokens
    delay: float  # seconds before each request
    retry_wait: float  # seconds after a 429 without Retry-After
    quota_words: tuple  # in a 429 message: this key is finished, waiting will not help


PROVIDERS = {
    "openrouter": Provider(
        "OpenRouter",
        "https://openrouter.ai/api/v1/chat/completions",
        "deepseek/deepseek-v4.1-flash",
        "OPENROUTER_API_KEY",
        "https://openrouter.ai/settings/keys",
        chunk_words=2500,
        max_answer=12000,
        delay=1,
        retry_wait=60,
        quota_words=("per day",),
    ),
    # Its 8192-token answer limit leaves less room for Vietnamese, hence the smaller chunk.
    "deepseek": Provider(
        "DeepSeek",
        "https://api.deepseek.com/chat/completions",
        "deepseek-flash",
        "DEEPSEEK_API_KEY",
        "https://platform.deepseek.com/api_keys",
        chunk_words=2000,
        max_answer=8192,
        delay=0,
        retry_wait=10,
        quota_words=("balance", "quota"),
    ),
}
DEFAULT_PROVIDER = "openrouter"
# One pinned host, so quality and context length cannot change in the middle of a book.
OPENROUTER_HOST = "deepinfra/fp8"
# Measured together; see docs/providers.md before changing one.
TEMPERATURE = 0.38
SAMPLING = {"top_p": 0.88, "frequency_penalty": 0.05, "presence_penalty": 0.0}
MAX_TOKENS = 12000
TIMEOUT = 600
# UTC hours, Monday to Friday, when DeepSeek charges double.
DEEPSEEK_PEAK_UTC = ((1, 4), (6, 10))


class BackendError(RuntimeError):
    """A request failed; the next one may work."""


class AnswerCut(BackendError):
    """The answer reached the token limit: the same request would be cut again, a shorter one may fit."""


class BackendUnusable(BackendError):
    """No key, no credit, or the run is stopping: every further request would fail too."""


# Set once the run is over, so threads stop before their next request.
STOP = threading.Event()


@dataclass(frozen=True)
class Backend:
    provider: str = DEFAULT_PROVIDER
    model: str = ""
    pin_host: bool = True

    def __post_init__(self):
        if self.provider not in PROVIDERS:
            raise ValueError(f"unknown provider {self.provider!r}")
        if not self.model:
            object.__setattr__(self, "model", PROVIDERS[self.provider].default_model)


def load_env() -> None:
    """KEY=VALUE lines into os.environ; a variable that is already set wins."""
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, equals, value = line.strip().partition("=")
        if equals and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def env_keys(name: str) -> list[str]:
    """Values of NAME, NAME_1, NAME_2, ... in that order; one variable may hold several, comma separated."""
    numbered = []
    for variable, value in os.environ.items():
        number = variable.removeprefix(name).lstrip("_")
        if variable.startswith(name) and (number.isdigit() or variable == name):
            numbered.append((int(number or 0), value))
    return [key.strip() for _, value in sorted(numbered) for key in value.split(",") if key.strip()]


load_env()
KEYS = {name: env_keys(provider.key_name) for name, provider in PROVIDERS.items()}
_next_key = dict.fromkeys(PROVIDERS, 0)
_KEY_LOCK = threading.Lock()


def next_key(provider: str) -> str:
    keys = KEYS[provider]
    if not keys:
        about = PROVIDERS[provider]
        raise BackendUnusable(f"chưa có {about.key_name} trong .env, lấy ở {about.key_page}")
    # Reading and advancing must be one step, or two threads get the same key.
    with _KEY_LOCK:
        key = keys[_next_key[provider] % len(keys)]
        _next_key[provider] += 1
    return key


USAGE = {"requests": 0, "input": 0, "cached": 0, "output": 0, "cost": 0.0}
_USAGE_LOCK = threading.Lock()


def account_usage(usage) -> None:
    """Add what one answer reports; only OpenRouter reports dollars."""
    if not isinstance(usage, dict):
        return

    def number(source, *names) -> float:
        return next((float(source[n]) for n in names if isinstance(source.get(n), (int, float))), 0.0)

    details = usage.get("prompt_tokens_details")
    found = {
        "input": number(usage, "prompt_tokens"),
        "output": number(usage, "completion_tokens"),
        "cached": number(usage, "prompt_cache_hit_tokens")
        or number(details if isinstance(details, dict) else {}, "cached_tokens"),
        "cost": number(usage, "cost"),
    }
    if any(found.values()):
        with _USAGE_LOCK:
            USAGE["requests"] += 1
            for name, value in found.items():
                USAGE[name] += value


def usage_summary() -> str:
    """What this run spent; '' when it made no request."""
    if not USAGE["requests"]:
        return ""
    cost = f", ${USAGE['cost']:.4f}" if USAGE["cost"] else ""
    return (
        f"Usage: {USAGE['requests']} request(s), {int(USAGE['input']):,} in"
        f" ({int(USAGE['cached']):,} cached), {int(USAGE['output']):,} out{cost}"
    )


def is_deepseek_peak(when: float | None = None) -> bool:
    now = datetime.datetime.fromtimestamp(time.time() if when is None else when, datetime.UTC)
    return now.weekday() < 5 and any(start <= now.hour < end for start, end in DEEPSEEK_PEAK_UTC)


def request_body(
    backend: Backend, system: str, user: str, temperature: float, max_tokens: int, json_mode: bool
) -> dict[str, Any]:
    body = {
        "model": backend.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": min(max_tokens, PROVIDERS[backend.provider].max_answer),
        **SAMPLING,
    }
    # Reasoning is on by default for some models; it eats the answer budget and can leave the text empty.
    if backend.provider == "deepseek":
        body["thinking"] = {"type": "disabled"}
    else:
        body["reasoning"] = {"enabled": False}
        if backend.model.startswith("openai/"):
            body["reasoning_effort"] = "low"
        if backend.pin_host:
            body["provider"] = {"order": [OPENROUTER_HOST], "allow_fallbacks": False}
            # The slug alone also matches its flex and priority endpoints.
            body["service_tier"] = "default"
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    return body


def _headers(key: str) -> dict[str, str]:
    return {"Content-Type": "application/json", "Authorization": "Bearer " + key, "User-Agent": "Nori"}


def _error_message(error: urllib.error.HTTPError) -> str:
    text = error.read().decode(errors="replace")
    try:
        return json.loads(text)["error"]["message"][:300]
    except ValueError, KeyError, TypeError:
        return text[:300]


def _not_served(backend: Backend, problem: str) -> str:
    """What to change after a 404: every other request would get the same answer."""
    if backend.provider != "openrouter" or not backend.pin_host:
        return f"{problem}. Không có máy chủ nào nhận model {backend.model}"
    lines = Path(__file__).read_text(encoding="utf-8").splitlines()
    line = next(n for n, text in enumerate(lines, 1) if text.startswith("OPENROUTER_HOST ="))
    return (
        f"máy chủ {OPENROUTER_HOST} không phục vụ model {backend.model} ({problem}). "
        f"Xem máy chủ đang có: https://openrouter.ai/api/v1/models/{backend.model}/endpoints. "
        f"Chọn một máy chủ rồi đổi OPENROUTER_HOST ở nori/model.py:{line}"
    )


def _retry_after(error: urllib.error.HTTPError, default: float) -> float:
    try:
        seconds = float(error.headers["Retry-After"])
    except KeyError, TypeError, ValueError:
        seconds = default
    return min(max(1, seconds), 120)


def ask(
    backend: Backend,
    system: str,
    user: str,
    *,
    temperature: float = TEMPERATURE,
    max_tokens: int = MAX_TOKENS,
    json_mode: bool = False,
) -> str:
    """One answer. Rate limits wait and move to the next key; anything else is raised."""
    about = PROVIDERS[backend.provider]
    data = json.dumps(request_body(backend, system, user, temperature, max_tokens, json_mode)).encode()
    keys = max(1, len(KEYS[backend.provider]))
    problem = ""
    for _ in range(3):
        finished_keys = 0
        for _ in range(keys):
            time.sleep(about.delay)
            if STOP.is_set():
                raise BackendUnusable("đã dừng, không gửi thêm")
            request = urllib.request.Request(about.url, data=data, headers=_headers(next_key(backend.provider)))
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                    answer = json.loads(response.read())
            except urllib.error.HTTPError as e:
                problem = f"{about.label} HTTP {e.code}: {_error_message(e)}"
                # This key is refused or out of credit; another one may still work.
                if e.code in (401, 402) or (e.code == 429 and any(w in problem.lower() for w in about.quota_words)):
                    finished_keys += 1
                elif e.code == 429:
                    time.sleep(_retry_after(e, about.retry_wait))
                elif e.code == 404:
                    raise BackendUnusable(_not_served(backend, problem)) from e
                else:
                    raise BackendError(problem) from e
                continue
            except OSError as e:  # URLError, and the timeouts and resets urlopen leaves raw
                raise BackendError(f"{about.label}: {e}") from e
            except ValueError as e:
                raise BackendError(f"{about.label}: trả lời không phải JSON") from e
            account_usage(answer.get("usage"))
            try:
                choice = answer["choices"][0]
                content, reason = choice["message"]["content"], choice.get("finish_reason")
            except KeyError, IndexError, TypeError:
                content = reason = None
            if reason == "length":
                raise AnswerCut(f"{about.label}: trả lời bị cắt vì quá dài")
            if not isinstance(content, str):
                raise BackendError(f"{about.label}: trả lời không có chữ: {json.dumps(answer)[:200]}")
            return content
        if finished_keys == keys:
            raise BackendUnusable(problem)
        time.sleep(5)
    raise BackendError(problem)
