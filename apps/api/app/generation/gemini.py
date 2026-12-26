"""Talks to Google's Gemini models, through its Interactions API.

On the free tier Google may use what is sent to improve its products, and people there may
read it. With billing turned on for the key's project, it may not.
"""

import asyncio
import json
import random
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Sequence
from contextlib import aclosing
from types import TracebackType
from typing import Any, Self

import httpx2

from app.generation.llm import (
    MAX_REPLY_TOKENS,
    Finished,
    Message,
    ModelError,
    StreamEvent,
    TextDelta,
)
from app.settings import get_settings

API_REVISION = "2026-05-20"
TIMEOUT = httpx2.Timeout(60, connect=5)
# Even at the lowest level these models may think a little first, which counts as output.
THINKING_LEVEL = "minimal"
THINKING_ROOM = 1000

# Limits per minute and overload pass quickly. Waits 2, 4 and then 8 seconds.
RATE_LIMITED = 429
OUTAGES = frozenset({500, 502, 503, 504})
BUSY = frozenset({"rate_limit_exceeded", "too_many_requests"})
OUT = frozenset({"api_error", "service_unavailable", "deadline_exceeded"})
ATTEMPTS = 4
DAILY_LIMIT = "quota_exceeded"
BAD_KEY = frozenset({"API_KEY_INVALID", "authentication", "permission_denied"})

DECLINED = frozenset(
    {
        "safety",
        "recitation",
        "language",
        "prohibited_content",
        "spii",
        "blocklist",
        "content_blocked",
    }
)


class _BusyError(Exception):
    """Nothing was written yet, so it can be asked again."""


class GeminiModel:
    """Use it with `async with`, so its connections are closed afterwards."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        url: str,
        max_reply_tokens: int = MAX_REPLY_TOKENS,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.model = model
        self._url = f"{url}/interactions"
        self._max_reply_tokens = max_reply_tokens
        self._sleep = sleep
        self._client = httpx2.AsyncClient(
            headers={"x-goog-api-key": api_key, "api-revision": API_REVISION},
            timeout=TIMEOUT,
            transport=transport,
        )

    @classmethod
    def from_settings(cls, model: str, *, max_reply_tokens: int = MAX_REPLY_TOKENS) -> Self:
        settings = get_settings()
        if settings.gemini_api_key is None:
            raise ModelError("GEMINI_API_KEY is not set. Add it to .env.")
        return cls(
            settings.gemini_api_key.get_secret_value(),
            model,
            url=settings.gemini_url,
            max_reply_tokens=max_reply_tokens,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._client.aclose()

    async def stream(self, messages: Sequence[Message]) -> AsyncIterator[StreamEvent]:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        [user] = [m.content for m in messages if m.role != "system"]
        body = {
            "model": self.model,
            **({"system_instruction": system} if system else {}),
            "input": user,
            "stream": True,
            # Or Google would keep every question and answer, to be continued later.
            "store": False,
            "generation_config": {
                "thinking_level": THINKING_LEVEL,
                "max_output_tokens": self._max_reply_tokens + THINKING_ROOM,
            },
        }
        for attempt in range(1, ATTEMPTS + 1):
            try:
                # Closed right away if the answer is stopped, so that Gemini stops writing it.
                async with aclosing(self._send(body)) as events:
                    async for event in events:
                        yield event
                return
            except _BusyError as busy:
                if attempt == ATTEMPTS:
                    raise ModelError(str(busy)) from None
            # Random, so that questions that were refused together don't return together.
            await self._sleep(2**attempt * random.uniform(0.75, 1))  # noqa: S311

    async def _send(self, body: dict[str, object]) -> AsyncGenerator[StreamEvent]:
        writing = False
        try:
            async with self._client.stream("POST", self._url, json=body) as response:
                if response.status_code != 200:
                    await response.aread()
                    raise _refusal(response.status_code, _code_in(response))
                async for line in response.aiter_lines():
                    if event := _event(line):
                        writing = True
                        yield event
                        if isinstance(event, Finished):
                            return
        except _BusyError as busy:
            # Trying again would show the start of the answer twice.
            if writing:
                raise ModelError(str(busy)) from None
            raise
        except httpx2.TimeoutException:
            raise ModelError("Gemini took too long to respond. Try again.") from None
        except httpx2.TransportError as error:
            # Never the error's own words, which could include the request.
            raise ModelError(
                f"Can't reach Gemini, which writes the answers ({type(error).__name__}). Try again."
            ) from None
        raise ModelError("The model stopped without finishing its answer.")


def _event(line: str) -> StreamEvent | None:
    """What one line of the stream means for the answer: nothing, for most of them."""
    if not line.startswith("data:"):
        return None
    data = line.removeprefix("data:").strip()
    if data == "[DONE]":
        return None
    try:
        event: dict[str, Any] = json.loads(data)
        match event.get("event_type"):
            case "step.delta" if event["delta"]["type"] == "text":
                return TextDelta(event["delta"]["text"]) if event["delta"]["text"] else None
            case "interaction.completed":
                return _finished(event["interaction"])
            case "error":
                raise _refusal(None, str(event["error"].get("code")))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ModelError("Gemini sent a response that can't be read.") from None
    return None


def _finished(interaction: dict[str, Any]) -> Finished:
    status = interaction["status"]
    if status not in ("completed", "incomplete"):
        raise ModelError("The model stopped without finishing its answer.")
    usage = interaction.get("usage") or {}
    return Finished(
        input_tokens=int(usage.get("total_input_tokens", 0)),
        output_tokens=int(usage.get("total_output_tokens", 0))
        + int(usage.get("total_thought_tokens", 0)),
        truncated=status == "incomplete",
    )


def _code_in(response: httpx2.Response) -> str:
    """Its name for the problem. Refusals from before the model is reached, such as for a wrong
    key, look different from what is documented: in a list, with the name among the details."""
    try:
        body = response.json()
        error = body[0]["error"] if isinstance(body, list) else body["error"]
        if isinstance(error["code"], str):
            return error["code"]
        details = error.get("details", [])
        if any("PerDay" in v.get("quotaId", "") for d in details for v in d.get("violations", [])):
            return DAILY_LIMIT
        reasons = [d["reason"] for d in details if "reason" in d]
        return str(reasons[0] if reasons else error.get("status", ""))
    except (ValueError, LookupError, TypeError, AttributeError):
        return ""


def _refusal(status: int | None, code: str) -> Exception:
    """`status` is None when Gemini took the question, but then couldn't go on."""
    where = f"HTTP {status}" if status else code
    if code in BUSY or (status == RATE_LIMITED and code != DAILY_LIMIT):
        return _BusyError("Gemini is answering too many questions. Wait a minute and try again.")
    if code in OUT or status in OUTAGES:
        return _BusyError(f"Gemini is having problems ({where}). Try again in a few minutes.")
    if status in (401, 403) or code in BAD_KEY:
        return ModelError(f"Gemini rejected the API key ({where}). Check GEMINI_API_KEY.")
    return ModelError(_explain(code, status))


def _explain(code: str, status: int | None = None) -> str:
    """Never the reply's own message, which could repeat what was in the documents."""
    if code == DAILY_LIMIT:
        return (
            "Gemini's limit on questions per day was reached. "
            "Try again after midnight Pacific Time."
        )
    if code in DECLINED:
        return "Gemini declined to answer this. Try asking it in another way."
    where = f"HTTP {status}, " if status else ""
    return f"Gemini couldn't answer ({where}{code or 'no reason given'}). Try again."
