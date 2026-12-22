"""Core routing logic.

The router keeps an ordered list of OpenAI-compatible providers. For each
chat-completion request it tries providers in order, skipping any provider
that is cooling down after a rate-limit (HTTP 429) or server error, and
returns the first successful response. Cooldowns honour the provider's
``Retry-After`` header when present.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

# Status codes that mean "this provider cannot serve right now, try the next".
RETRYABLE_STATUSES = {408, 425, 429, 500, 502, 503, 504}

Transport = Callable[[str, dict, dict, float], tuple[int, dict, dict]]


def _urllib_transport(url: str, payload: dict, headers: dict, timeout: float):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8") or "{}")
            return response.status, dict(response.headers), body
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw or "{}")
        except json.JSONDecodeError:
            body = {"error": {"message": raw[:500]}}
        return exc.code, dict(exc.headers or {}), body


@dataclass
class Provider:
    """One OpenAI-compatible upstream."""

    name: str
    base_url: str
    model: str
    api_key_env: str = ""
    api_key: str = ""
    extra_headers: dict = field(default_factory=dict)
    cooldown_seconds: float = 60.0

    def resolved_key(self) -> str:
        if self.api_key:
            return self.api_key
        if self.api_key_env:
            return os.environ.get(self.api_key_env, "")
        return ""

    def available(self) -> bool:
        # Providers without a key env var are assumed keyless (e.g. local).
        return bool(self.resolved_key()) or not self.api_key_env


class RouterError(RuntimeError):
    """Raised when every provider failed or is cooling down."""

    def __init__(self, message: str, attempts: list[dict]):
        super().__init__(message)
        self.attempts = attempts


class QuotaRouter:
    def __init__(
        self,
        providers: list[Provider],
        timeout: float = 60.0,
        transport: Optional[Transport] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        if not providers:
            raise ValueError("at least one provider is required")
        self.providers = providers
        self.timeout = timeout
        self.transport = transport or _urllib_transport
        self.clock = clock
        self._cooldown_until: dict[str, float] = {}

    def cooling_down(self, provider: Provider) -> bool:
        return self._cooldown_until.get(provider.name, 0.0) > self.clock()

    def status(self) -> list[dict]:
        now = self.clock()
        rows = []
        for provider in self.providers:
            until = self._cooldown_until.get(provider.name, 0.0)
            rows.append(
                {
                    "name": provider.name,
                    "model": provider.model,
                    "configured": provider.available(),
                    "cooldown_remaining_seconds": max(0.0, round(until - now, 1)),
                }
            )
        return rows

    def chat(self, messages: list[dict], **params: Any) -> dict:
        """Send a chat completion, falling back across providers.

        Returns the provider's JSON response with an extra ``_router``
        field naming the provider that served it and the attempts made.
        """
        attempts: list[dict] = []
        for provider in self.providers:
            if not provider.available():
                attempts.append({"provider": provider.name, "skipped": "no api key"})
                continue
            if self.cooling_down(provider):
                attempts.append({"provider": provider.name, "skipped": "cooldown"})
                continue
            payload = {"model": provider.model, "messages": messages, **params}
            headers = dict(provider.extra_headers)
            key = provider.resolved_key()
            if key:
                headers["Authorization"] = f"Bearer {key}"
            url = provider.base_url.rstrip("/") + "/chat/completions"
            try:
                status, resp_headers, body = self.transport(
                    url, payload, headers, self.timeout
                )
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                attempts.append({"provider": provider.name, "error": str(exc)})
                self._cool_down(provider, None)
                continue
            if status < 400:
                body = dict(body)
                body["_router"] = {"provider": provider.name, "attempts": attempts}
                return body
            attempts.append({"provider": provider.name, "status": status})
            if status in RETRYABLE_STATUSES:
                self._cool_down(provider, resp_headers)
                continue
            # Non-retryable (e.g. 400/401/403): surface it, do not burn the
            # remaining providers on a request that is wrong everywhere.
            raise RouterError(
                f"provider {provider.name} returned HTTP {status}: "
                f"{json.dumps(body)[:300]}",
                attempts,
            )
        raise RouterError("all providers exhausted or cooling down", attempts)

    def _cool_down(self, provider: Provider, headers: Optional[dict]) -> None:
        delay = provider.cooldown_seconds
        if headers:
            retry_after = headers.get("Retry-After") or headers.get("retry-after")
            if retry_after:
                try:
                    delay = max(delay, float(retry_after))
                except (TypeError, ValueError):
                    pass
        self._cooldown_until[provider.name] = self.clock() + delay


def default_providers() -> list[Provider]:
    """Free-tier presets. Only providers whose API key env var is set run.

    Model names are examples; free catalogues rotate, so override them in
    your config. Check each provider's current free-tier terms before use.
    """
    return [
        Provider(
            name="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
            model=os.environ.get("FREEQUOTA_GEMINI_MODEL", "gemini-3.5-flash-lite"),
            api_key_env="GEMINI_API_KEY",
        ),
        Provider(
            name="groq",
            base_url="https://api.groq.com/openai/v1",
            model=os.environ.get("FREEQUOTA_GROQ_MODEL", "openai/gpt-oss-120b"),
            api_key_env="GROQ_API_KEY",
        ),
        Provider(
            name="openrouter",
            base_url="https://openrouter.ai/api/v1",
            model=os.environ.get("FREEQUOTA_OPENROUTER_MODEL", "openrouter/free"),
            api_key_env="OPENROUTER_API_KEY",
        ),
        Provider(
            name="nvidia",
            base_url="https://integrate.api.nvidia.com/v1",
            model=os.environ.get(
                "FREEQUOTA_NVIDIA_MODEL", "meta/llama-3.3-70b-instruct"
            ),
            api_key_env="NVIDIA_API_KEY",
        ),
        Provider(
            name="cloudflare",
            base_url=os.environ.get("FREEQUOTA_CLOUDFLARE_BASE_URL", ""),
            model=os.environ.get(
                "FREEQUOTA_CLOUDFLARE_MODEL", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
            ),
            api_key_env="CLOUDFLARE_API_KEY",
        ),
    ]
