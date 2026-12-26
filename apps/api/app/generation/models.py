"""Picks the model that writes: one of Google's by its name, or else one run by Ollama."""

import asyncio
import sys
from contextlib import AbstractAsyncContextManager

from app.generation.gemini import GeminiModel
from app.generation.llm import (
    MAX_REPLY_TOKENS,
    TEMPERATURE,
    ChatModel,
    Message,
    ModelError,
    OllamaModel,
    TextDelta,
)
from app.settings import get_settings


def answer_model(
    *, max_reply_tokens: int = MAX_REPLY_TOKENS, temperature: float = TEMPERATURE
) -> AbstractAsyncContextManager[ChatModel]:
    """`temperature` is only for Ollama, because Gemini ignores it."""
    settings = get_settings()
    if settings.answer_model.startswith("gemini-"):
        return GeminiModel.from_settings(settings.answer_model, max_reply_tokens=max_reply_tokens)
    return OllamaModel(
        settings.ollama_url,
        settings.answer_model,
        temperature=temperature,
        max_reply_tokens=max_reply_tokens,
    )


async def _main(prompt: str) -> None:
    async with answer_model() as model:
        async for event in model.stream([Message("user", prompt)]):
            if isinstance(event, TextDelta):
                print(event.text, end="", flush=True)
            else:
                cut = ", cut off" if event.truncated else ""
                print(f"\n[{event.input_tokens} tokens in, {event.output_tokens} out{cut}]")


if __name__ == "__main__":
    # Try it: python -m app.generation.models "Say hello in French"
    try:
        asyncio.run(_main(" ".join(sys.argv[1:]) or "Say hello."))
    except ModelError as error:
        raise SystemExit(str(error)) from None
