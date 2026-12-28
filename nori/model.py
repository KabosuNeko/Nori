"""Calls to OpenRouter and DeepSeek: keys, retries, cost."""
from __future__ import annotations

import datetime
import json
import os
import threading
import time
import urllib.error
import urllib.request

PROVIDERS = ("openrouter", "deepseek")
DEFAULT_PROVIDER = "openrouter"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# Default model: current V4.1 build; accepts every sampling param we send and
# is the cheapest good one measured. Live prices: https://openrouter.ai/api/v1/models.
DEFAULT_OPENROUTER_MODEL = "deepseek/deepseek-v4.1-flash"
DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
# Official DeepSeek API: "deepseek-flash" is the current name (DeepSeek-V4.1-
# Flash). The legacy names "deepseek-v4-flash"/"deepseek-chat" are still
# accepted but point at retired builds (served by V4.1-Flash, same price).
DEFAULT_DEEPSEEK_MODEL = "deepseek-flash"
# DeepSeek bills PEAK at double the off-peak rate, and the output rate is the
# expensive half ($0.60/M off-peak vs $1.20/M peak for flash). Peak is
# 01:00-04:00 and 06:00-10:00 UTC, Mon-Fri (off-peak: everything else, incl.
# weekends) — i.e. 08:00-11:00 and 13:00-17:00 Vietnam time. Driving a run
# outside those windows halves the bill for free.
DEEPSEEK_PEAK_UTC = ((1, 4), (6, 10))


def is_deepseek_peak(when: float | None = None) -> bool:
    """True inside DeepSeek's peak-price window (every token costs double)."""
    t = datetime.datetime.fromtimestamp(time.time() if when is None else when,
                                      datetime.timezone.utc)
    if t.weekday() >= 5:
        return False
    return any(start <= t.hour < end for start, end in DEEPSEEK_PEAK_UTC)


# Token/cost accounting for the run: every response already carries `usage`, so
# a run can report what it really spent instead of guessing from prompt size.
# OpenRouter reports a real dollar cost; DeepSeek reports tokens only.
USAGE = {"requests": 0, "input": 0, "cached": 0, "output": 0, "cost": 0.0}
_USAGE_LOCK = threading.Lock()


def _account_usage(usage) -> None:
    if not isinstance(usage, dict):
        return

    def num(*keys) -> float:
        for k in keys:
            v = usage.get(k)
            if isinstance(v, (int, float)):
                return float(v)
        return 0.0

    cached = num("prompt_cache_hit_tokens", "cache_read_input_tokens")
    details = usage.get("prompt_tokens_details")
    if not cached and isinstance(details, dict) and isinstance(details.get("cached_tokens"), (int, float)):
        cached = float(details["cached_tokens"])
    input_t = num("prompt_tokens", "input_tokens")
    output_t = num("completion_tokens", "output_tokens")
    cost = num("cost")
    if not (input_t or output_t or cached or cost):
        return  # provider reported nothing: don't count it as a request
    with _USAGE_LOCK:
        USAGE["requests"] += 1
        USAGE["input"] += input_t
        USAGE["cached"] += cached
        USAGE["output"] += output_t
        USAGE["cost"] += cost


def usage_summary() -> str:
    """What this run actually spent ('' when no request was made)."""
    if not USAGE["requests"]:
        return ""
    text = (f"Usage: {USAGE['requests']} request(s), {int(USAGE['input']):,} in"
            f" ({int(USAGE['cached']):,} cached), {int(USAGE['output']):,} out")
    if USAGE["cost"]:
        text += f", ${USAGE['cost']:.4f}"
    return text


# OpenRouter endpoint-provider lock: only this provider is used and endpoint
# fallback is forbidden, so a mid-run provider swap can never change
# context/quality. Default "StreamLake" (JSON round-trip compatible, 60 tps
# measured). Override via --or-provider, disable via --no-or-lock.
OPENROUTER_PROVIDER = "StreamLake"
OPENROUTER_LOCK = {"provider": OPENROUTER_PROVIDER, "enabled": True}
# Extra sampling params for OpenRouter and DeepSeek (chosen setup: temperature 0.38
# is the CLI default; these keep output consistent for long translation runs).
SAMPLE_PARAMS = {"top_p": 0.88, "frequency_penalty": 0.05,
                 "presence_penalty": 0.0}
ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")


def load_env(path: str = ENV_PATH) -> None:
    """Load KEY=VALUE lines from .env into os.environ (never overwrite)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()


def _collect_env_keys(prefix: str) -> list:
    """Return API keys from env vars starting with `prefix`.

    Ordered deterministically: un-suffixed / `_1` first, then `_2`, `_3`, ...
    so the primary (e.g. paid) key is used before aux/free ones instead of
    relying on the arbitrary `os.environ` dict order.
    """
    def _rank(item):
        rest = item[0][len(prefix):].lstrip("_")
        return (0 if not rest else int(rest), item[0])

    entries = []
    for k, v in os.environ.items():
        if not (k.startswith(prefix) and v):
            continue
        suffix = k[len(prefix):]
        if suffix and not (suffix.startswith("_") and suffix.lstrip("_").isdigit()):
            continue
        for s in v.split(","):
            if s.strip():
                entries.append((k, s.strip()))
    entries.sort(key=_rank)
    return [val for _name, val in entries]


OPENROUTER_KEYS = _collect_env_keys("OPENROUTER_API_KEY")
DEEPSEEK_KEYS = _collect_env_keys("DEEPSEEK_API_KEY")
_KEY_HELP = {
    "OPENROUTER": "Add it to .env as OPENROUTER_API_KEY=... "
                  "(get one at https://openrouter.ai/settings/keys)",
    "DEEPSEEK": "Add it to .env as DEEPSEEK_API_KEY=... "
                "(get one at https://platform.deepseek.com/api_keys)",
}
_KEY_IDX = dict.fromkeys(_KEY_HELP, 0)
# --parallel translates chapters in threads: picking a key and moving to the next
# one must be a single step, or two threads get the same key.
_KEY_LOCK = threading.Lock()


def _api_key(name: str, keys: list) -> str:
    if not keys:
        raise BackendUnusable(f"{name}_API_KEY is not set. {_KEY_HELP[name]}")
    with _KEY_LOCK:
        key = keys[_KEY_IDX[name] % len(keys)]
        _KEY_IDX[name] += 1
    return key


class ServerError(RuntimeError):
    pass


class BackendRequest(RuntimeError):
    pass


class BackendUnusable(BackendRequest):
    """No key, no credit, or the run is stopping: every further request would fail too."""


# Set once the run is over, so threads stop before their next request.
STOP = threading.Event()


def translate(model: str, system: str, user: str, temperature: float, max_tokens: int,
              timeout: int, json_mode: bool = False,
              provider: str = DEFAULT_PROVIDER,
              openrouter_delay: float = 0.0,
              deepseek_delay: float = 0.0) -> str:
    """Translate a single prompt via OpenRouter or DeepSeek; never switches between them."""
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}")
    if provider == "deepseek":
        return _translate_deepseek(model=model, system=system, user=user,
                                   temperature=temperature, max_tokens=max_tokens,
                                   timeout=timeout, json_mode=json_mode,
                                   delay=deepseek_delay)
    return _translate_openrouter(model=model, system=system, user=user,
                                 temperature=temperature, max_tokens=max_tokens,
                                 timeout=timeout, json_mode=json_mode,
                                 delay=openrouter_delay)


def _deepseek_payload(model: str, system: str, user: str, temperature: float,
                      max_tokens: int, json_mode: bool) -> dict:
    """Build the DeepSeek API request body.

    Thinking mode is ENABLED by default on the official API and would burn the
    output budget on chain-of-thought (and can leave content empty), so it is
    pinned off explicitly, same as OpenRouter's reasoning.enabled=false.
    """
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": min(max_tokens, 8192),
        "thinking": {"type": "disabled"},
    }
    payload.update(SAMPLE_PARAMS)
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    return payload


def _chat_with_retry(label, url, keys, get_key, make_payload, make_headers, timeout, *, delay=0.0, retry_default=10.0, quota_markers=(),
                     quota_note="", backend_codes=(500, 502, 503), outer_wait=2.0) -> str:
    """Shared key-rotation/retry loop for OpenAI-compat chat providers."""
    last_err = None
    nkeys = max(1, len(keys))
    for _ in range(3):
        out_of_quota = 0
        for _ in range(nkeys):
            if delay:
                time.sleep(delay)
            if STOP.is_set():
                raise BackendUnusable("đã dừng, không gửi thêm")
            key = get_key()
            payload = make_payload()
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode(), headers=make_headers(key))
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode())
                _account_usage(data.get("usage"))
                try:
                    content = data["choices"][0]["message"]["content"]
                except (KeyError, IndexError, TypeError):
                    content = None
                if not isinstance(content, str):
                    raise BackendRequest(f"{label}: answer without text: {json.dumps(data)[:200]}")
                return content
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="replace")
                try:
                    err_msg = json.loads(body).get("error", {}).get("message", "")
                except Exception:
                    err_msg = ""
                if e.code == 429:
                    last_err = BackendRequest(f"{label} rate limit (429): {err_msg[:200]}")
                    low = err_msg.lower()
                    if quota_markers and any(m in low for m in quota_markers):
                        last_err = BackendRequest(last_err.args[0] + quota_note)
                        out_of_quota += 1
                        continue
                    retry_header = e.headers.get("Retry-After") if getattr(e, "headers", None) else None
                    retry_sec = retry_default
                    if retry_header:
                        try:
                            retry_sec = float(retry_header)
                        except (ValueError, TypeError):
                            retry_sec = retry_default
                    time.sleep(min(max(1, retry_sec), 120))
                    continue
                if e.code in (401, 402):  # this key is refused or has no credit; another may work
                    last_err = BackendRequest(f"{label} HTTP {e.code}: {err_msg or body[:300]}")
                    out_of_quota += 1
                    continue
                if e.code in backend_codes:
                    raise BackendRequest(f"{label} backend error ({e.code}): {err_msg[:200]}")
                raise RuntimeError(f"{label} HTTP {e.code}: {err_msg or body[:300]}") from e
            except OSError as e:  # URLError, plus read timeouts/resets urlopen leaves raw
                raise ServerError(str(e)) from e
        if out_of_quota == nkeys:
            raise BackendUnusable(str(last_err))
        time.sleep(outer_wait)
    raise last_err if last_err is not None else BackendRequest(f"{label}: all keys failed")


def _translate_deepseek(model: str, system: str, user: str, temperature: float,
                        max_tokens: int, timeout: int, json_mode: bool = False,
                        delay: float = 0.0) -> str:
    """Call DeepSeek official API (https://api.deepseek.com)."""
    return _chat_with_retry(
        "DeepSeek", DEEPSEEK_URL, DEEPSEEK_KEYS, lambda: _api_key("DEEPSEEK", DEEPSEEK_KEYS),
        lambda: _deepseek_payload(model, system, user, temperature, max_tokens, json_mode),
        lambda key: {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Mozilla/5.0",
        },
        timeout, delay=delay, retry_default=10.0,
        quota_markers=("balance", "quota"), quota_note=" (insufficient balance/quota)",
        backend_codes=(500, 502, 503), outer_wait=2.0)


def _openrouter_payload(model: str, system: str, user: str, temperature: float,
                        max_tokens: int, json_mode: bool) -> dict:
    """Build the OpenRouter request body (extracted so tests can pin it)."""
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        # Hybrid reasoning models (deepseek v3.x, etc.) default to
        # non-thinking on OpenRouter, but pin it off explicitly so a
        # provider override can never burn the output budget on
        # thinking tokens (which would truncate the JSON answer).
        "reasoning": {"enabled": False},
    }
    payload.update(SAMPLE_PARAMS)
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if OPENROUTER_LOCK["enabled"]:
        payload["provider"] = {"order": [OPENROUTER_LOCK["provider"]],
                               "allow_fallbacks": False}
    # OpenAI-prefixed reasoning models wrap output in <thinking> blocks
    # unless told otherwise; other models may reject reasoning_effort.
    if model.startswith("openai/"):
        payload["reasoning_effort"] = "low"
    return payload


def _openrouter_headers(key: str) -> dict:
    """Headers for every OpenRouter call."""
    return {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + key,
        "HTTP-Referer": "https://github.com/novel-translator",
        "X-Title": "Nori",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Mozilla/5.0",
    }


def _translate_openrouter(model: str, system: str, user: str, temperature: float,
                          max_tokens: int, timeout: int, json_mode: bool = False,
                          delay: float = 0.0) -> str:
    """Call the OpenRouter API (OpenAI-compatible chat/completions).

    OpenRouter free models (:free suffix) are paced by a per-model request/day
    budget. We sleep `delay` before each call to stay under it; on 429 we wait
    and retry. Free models can be temporarily offline, so a clear error is
    surfaced instead of silently degrading.
    """
    return _chat_with_retry(
        "OpenRouter", OPENROUTER_URL, OPENROUTER_KEYS,
        lambda: _api_key("OPENROUTER", OPENROUTER_KEYS),
        lambda: _openrouter_payload(model, system, user, temperature, max_tokens, json_mode),
        _openrouter_headers, timeout, delay=delay, retry_default=60.0,
        quota_markers=("per day",), quota_note=" (daily quota exhausted)",
        backend_codes=(500, 502, 503), outer_wait=5.0)
