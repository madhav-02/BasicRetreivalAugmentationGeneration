"""Talks to the language model that writes answers: a local model run by Ollama.

Answers are streamed, so text can be shown as it is written. Everything else in the app
uses ChatModel, so a different model or provider can be swapped in behind it.
"""

import asyncio
import json
import sys
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from types import TracebackType
from typing import Literal, Protocol, Self

import httpx2

from app.settings import get_settings

# The first answer after a while waits for the model to load into memory, which can take
# a while on a laptop. After that, text should start arriving within seconds.
TIMEOUT = httpx2.Timeout(180, connect=5)
# Ollama's default context is only a few thousand tokens. Eight passages, the question
# and the instructions need more, and anything past the limit is silently dropped.
CONTEXT_TOKENS = 16_384
# Low, so answers stick to the passages instead of improvising.
TEMPERATURE = 0.2
# A small model sometimes gets stuck and writes without end. Real answers are a few hundred
# tokens at most, so this only ever stops a runaway one.
MAX_REPLY_TOKENS = 1500
# Keeps the model loaded between questions, so each one doesn't wait for it to load.
KEEP_ALIVE = "15m"

# Ollama says it is busy when too many requests are waiting. That passes quickly.
BUSY = 503
BUSY_ATTEMPTS = 4
BUSY_WAIT_SECONDS = 2

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class Finished:
    input_tokens: int
    output_tokens: int
    # True when the answer was cut off by the length limit rather than finished.
    truncated: bool


StreamEvent = TextDelta | Finished


@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    truncated: bool


class ModelError(Exception):
    """The model could not answer. The message says how to fix it, where that is known."""


class ChatModel(Protocol):
    model: str

    def stream(self, messages: Sequence[Message]) -> AsyncIterator[StreamEvent]: ...


async def complete(model: ChatModel, messages: Sequence[Message]) -> Completion:
    """The whole answer at once, for when it doesn't need to be shown as it is written."""
    parts: list[str] = []
    async for event in model.stream(messages):
        if isinstance(event, TextDelta):
            parts.append(event.text)
        else:
            return Completion(
                "".join(parts), event.input_tokens, event.output_tokens, event.truncated
            )
    raise ModelError("The model stopped without finishing its answer.")


class OllamaModel:
    """A model served by the Ollama app. Use it with `async with`."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        temperature: float = TEMPERATURE,
        max_reply_tokens: int = MAX_REPLY_TOKENS,
        reply_schema: dict[str, object] | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """`reply_schema` is a JSON schema that every reply is forced to follow."""
        self.model = model
        self._temperature = temperature
        self._max_reply_tokens = max_reply_tokens
        self._reply_schema = reply_schema
        self._sleep = sleep
        self._base_url = base_url.rstrip("/")
        self._client = httpx2.AsyncClient(timeout=TIMEOUT, transport=transport)

    @classmethod
    def from_settings(cls) -> Self:
        settings = get_settings()
        return cls(settings.ollama_url, settings.answer_model)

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
        body: dict[str, object] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
            # Thinking out loud first makes small models much slower, for little gain here.
            "think": False,
            "keep_alive": KEEP_ALIVE,
            "options": {
                "temperature": self._temperature,
                "num_ctx": CONTEXT_TOKENS,
                "num_predict": self._max_reply_tokens,
            },
        }
        if self._reply_schema is not None:
            body["format"] = self._reply_schema
        for attempt in range(1, BUSY_ATTEMPTS + 1):
            busy = False
            # Closed right away if the answer is stopped, so that Ollama stops writing it.
            async with aclosing(self._send(body)) as events:
                async for event in events:
                    if event is None:
                        busy = True
                    else:
                        yield event
            if not busy:
                return
            if attempt < BUSY_ATTEMPTS:
                await self._sleep(BUSY_WAIT_SECONDS)
        raise ModelError("Ollama is busy with other work. Wait a moment and try again.")

    async def _send(self, body: dict[str, object]) -> AsyncGenerator[StreamEvent | None]:
        """One request. Gives only None if Ollama was too busy to start on it."""
        try:
            async with self._client.stream(
                "POST", f"{self._base_url}/api/chat", json=body
            ) as response:
                if response.status_code == BUSY:
                    yield None
                    return
                if response.status_code != 200:
                    await response.aread()
                    raise ModelError(self._describe(response))
                async for line in response.aiter_lines():
                    if line.strip():
                        event = self._event(line)
                        if event is not None:
                            yield event
                        if isinstance(event, Finished):
                            return
        except httpx2.ConnectError:
            raise ModelError(
                f"Can't reach Ollama at {self._base_url}. Is the Ollama app running?"
            ) from None
        except httpx2.TimeoutException:
            raise ModelError("The model took too long to respond. Try again.") from None
        except httpx2.TransportError as error:
            raise ModelError(
                f"Lost the connection to Ollama ({type(error).__name__}). Try again."
            ) from None
        raise ModelError("The model stopped without finishing its answer.")

    @staticmethod
    def _event(line: str) -> StreamEvent | None:
        try:
            chunk = json.loads(line)
        except ValueError:
            raise ModelError("Ollama sent a response that isn't valid JSON.") from None
        if "error" in chunk:
            raise ModelError(f"The model failed: {str(chunk['error'])[:300]}")
        if chunk.get("done"):
            return Finished(
                input_tokens=int(chunk.get("prompt_eval_count", 0)),
                output_tokens=int(chunk.get("eval_count", 0)),
                truncated=chunk.get("done_reason") == "length",
            )
        text = chunk.get("message", {}).get("content", "")
        return TextDelta(text) if text else None

    def _describe(self, response: httpx2.Response) -> str:
        try:
            detail = str(response.json().get("error", ""))[:300]
        except ValueError:
            detail = ""
        if response.status_code == 404:
            return f"The model {self.model} isn't downloaded. Run: ollama pull {self.model}"
        return (
            f"Ollama request failed (HTTP {response.status_code}){': ' + detail if detail else ''}"
        )


async def _main(prompt: str) -> None:
    async with OllamaModel.from_settings() as model:
        async for event in model.stream([Message("user", prompt)]):
            if isinstance(event, TextDelta):
                print(event.text, end="", flush=True)
            else:
                cut = ", cut off" if event.truncated else ""
                print(f"\n[{event.input_tokens} tokens in, {event.output_tokens} out{cut}]")


if __name__ == "__main__":
    # Try it: python -m app.generation.llm "Say hello in French"
    try:
        asyncio.run(_main(" ".join(sys.argv[1:]) or "Say hello."))
    except ModelError as error:
        raise SystemExit(str(error)) from None
