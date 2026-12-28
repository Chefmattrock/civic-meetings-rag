import asyncio
import logging
import time
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class AgentAIRateLimitError(Exception):
    """Raised when Agent.ai returns 429 and retries are exhausted."""


class AgentAIClient:
    """Thin wrapper around Agent.ai REST action endpoints."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._last_request_at = 0.0
        self._lock = asyncio.Lock()
        self.request_count = 0

    async def _rate_limit(self) -> None:
        async with self._lock:
            min_interval = 1.0 / max(self.settings.agent_ai_rate_limit_per_sec, 0.1)
            elapsed = time.monotonic() - self._last_request_at
            if elapsed < min_interval:
                await asyncio.sleep(min_interval - elapsed)
            self._last_request_at = time.monotonic()

    @staticmethod
    def _retry_after_seconds(response: httpx.Response, attempt: int) -> float:
        raw = response.headers.get("Retry-After")
        if raw:
            try:
                wait = max(float(raw), 1.0)
                # Daily quota resets can advertise multi-hour waits — fail fast instead.
                if wait > 600:
                    raise AgentAIRateLimitError(
                        f"Agent.ai daily quota exhausted (retry after {wait:.0f}s). "
                        "Wait for reset or raise your plan limit."
                    )
                return wait
            except ValueError:
                pass
        # Exponential backoff capped at 2 minutes when Retry-After is absent.
        return min(120.0, 5.0 * (2 ** (attempt - 1)))

    async def _call_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.settings.agent_ai_api_key:
            raise ValueError("AGENT_AI_API_KEY is not set")

        url = f"{self.settings.agent_ai_base_url}/action/{action}"
        headers = {
            "Authorization": f"Bearer {self.settings.agent_ai_api_key}",
            "Content-Type": "application/json",
        }

        rate_limit_attempts = 0
        other_attempts = 0
        max_429 = self.settings.agent_ai_429_max_retries
        max_other = self.settings.agent_ai_max_retries

        while True:
            await self._rate_limit()
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(url, json=payload, headers=headers)

            if response.status_code == 429:
                rate_limit_attempts += 1
                if rate_limit_attempts > max_429:
                    raise AgentAIRateLimitError(
                        f"Agent.ai rate limit exceeded for {action} after {max_429} retries"
                    )
                wait = self._retry_after_seconds(response, rate_limit_attempts)
                logger.warning(
                    "Agent.ai 429 on %s — sleeping %.0fs (retry %d/%d)",
                    action,
                    wait,
                    rate_limit_attempts,
                    max_429,
                )
                await asyncio.sleep(wait)
                continue

            if response.status_code >= 500:
                other_attempts += 1
                if other_attempts >= max_other:
                    response.raise_for_status()
                wait = min(30.0, 2.0 ** other_attempts)
                logger.warning(
                    "Agent.ai %s on %s — sleeping %.0fs (retry %d/%d)",
                    response.status_code,
                    action,
                    wait,
                    other_attempts,
                    max_other,
                )
                await asyncio.sleep(wait)
                continue

            response.raise_for_status()
            self.request_count += 1
            data = response.json()
            if isinstance(data, dict) and "response" in data:
                return data["response"]
            return data

    async def run_youtube_search(self, query: str) -> dict[str, Any]:
        return await self._call_action("run_youtube_search", {"query": query})

    async def get_search_results(
        self, query: str, search_engine: str = "google"
    ) -> dict[str, Any]:
        return await self._call_action(
            "get_search_results",
            {"query": query, "search_engine": search_engine},
        )

    async def get_youtube_channel(self, url: str) -> dict[str, Any]:
        return await self._call_action("get_youtube_channel", {"url": url})

    async def get_youtube_transcript(self, url: str) -> dict[str, Any]:
        return await self._call_action("get_youtube_transcript", {"url": url})

    async def grab_web_text(self, url: str) -> dict[str, Any]:
        return await self._call_action("grab_web_text", {"url": url})

    async def invoke_llm(self, prompt: str, model: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"prompt": prompt}
        if model:
            payload["model"] = model
        return await self._call_action("invoke_llm", payload)
