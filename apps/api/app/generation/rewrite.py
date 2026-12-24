"""Turns a follow-up into a question that makes sense on its own.

"What about part-time staff?" gives search nothing to look for. With the conversation so
far, the model can write out what was meant: "How much leave do part-time staff get?"
"""

import asyncio
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from app.generation.citations import MARKER
from app.generation.llm import ChatModel, Message, ModelError, OllamaModel, complete
from app.settings import get_settings
from app.tracing import Trace

logger = logging.getLogger(__name__)

# Follow-ups almost always refer to something recent, and a long history slows the model.
MAX_EXCHANGES = 3
MAX_ANSWER_LENGTH = 1000

# A longer rewrite than this is the model rambling, or answering instead.
MAX_REPLY_TOKENS = 150

SYSTEM_PROMPT = """\
You prepare questions for a search engine that can't see the conversation. Rewrite the user's \
last question so that it makes sense on its own.

Rules:
- Replace words like "it", "that", "they" or "the second one" with what they refer to.
- Add whatever the question leaves out because it was already being talked about.
- If the last question already makes sense on its own, or changes the subject, repeat it \
exactly.
- Keep names, codes and numbers exactly as written, and keep the user's language.
- Never answer the question, and add no facts beyond what is needed to say what it is about.
- Reply with the question only."""


@dataclass(frozen=True)
class Exchange:
    """A question asked earlier, and the answer it got."""

    question: str
    answer: str


def rewrite_model() -> OllamaModel:
    settings = get_settings()
    return OllamaModel(
        settings.ollama_url,
        settings.answer_model,
        temperature=0,  # there is one right rewrite, so no variety is wanted
        max_reply_tokens=MAX_REPLY_TOKENS,
    )


def build_messages(question: str, history: Sequence[Exchange]) -> list[Message]:
    lines = []
    for exchange in history[-MAX_EXCHANGES:]:
        answer = MARKER.sub("", exchange.answer)[:MAX_ANSWER_LENGTH]
        lines += [f"User: {exchange.question}", f"Assistant: {answer}"]
    conversation = "\n".join(lines)
    content = f"Conversation:\n{conversation}\n\nLast question: {question}\n\nRewritten question:"
    return [Message("system", SYSTEM_PROMPT), Message("user", content)]


async def standalone_question(
    model: ChatModel, question: str, history: Sequence[Exchange], trace: Trace | None = None
) -> str:
    """`question` as it would be asked by itself. The first question of a conversation
    already is. If the rewrite can't be used, the question is searched for as it was typed."""
    if not history:
        return question
    trace = trace or Trace()
    with trace.timed("rewrite"):
        reply = await complete(model, build_messages(question, history))
    trace.tokens["rewrite_in"] = reply.input_tokens
    trace.tokens["rewrite_out"] = reply.output_tokens
    rewritten = " ".join(reply.text.split()).strip('"')
    if reply.truncated or not rewritten:
        logger.warning("The rewritten question couldn't be used")
        return question
    return rewritten


async def _main(first: str, answer: str, question: str) -> None:
    async with rewrite_model() as model:
        print(await standalone_question(model, question, [Exchange(first, answer)]))


if __name__ == "__main__":
    # Try it: python -m app.generation.rewrite "How much leave do I get?" "25 days" "And part-time?"
    if len(sys.argv) != 4:
        raise SystemExit("Give a first question, its answer and the follow-up.")
    try:
        asyncio.run(_main(*sys.argv[1:]))
    except ModelError as error:
        raise SystemExit(str(error)) from None
