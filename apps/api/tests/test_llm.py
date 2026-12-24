import asyncio
import json
from collections.abc import Callable

import httpx2
import pytest

from app.generation.llm import (
    BUSY_ATTEMPTS,
    CONTEXT_TOKENS,
    MAX_REPLY_TOKENS,
    Completion,
    Finished,
    Message,
    ModelError,
    OllamaModel,
    StreamEvent,
    TextDelta,
    complete,
)

Handler = Callable[[httpx2.Request], httpx2.Response]
QUESTION = [Message("system", "Be brief."), Message("user", "Hello?")]


def ndjson(*chunks: dict[str, object]) -> httpx2.Response:
    body = "".join(json.dumps(c) + "\n" for c in chunks)
    return httpx2.Response(200, content=body.encode())


def part(text: str) -> dict[str, object]:
    return {"model": "m", "message": {"role": "assistant", "content": text}, "done": False}


def done(reason: str = "stop") -> dict[str, object]:
    return {"done": True, "done_reason": reason, "prompt_eval_count": 12, "eval_count": 3}


class FakeOllama:
    def __init__(self, reply: httpx2.Response | Exception) -> None:
        self.reply = reply
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def collect(fake: FakeOllama) -> list[StreamEvent]:
    async def run() -> list[StreamEvent]:
        transport = httpx2.MockTransport(fake.handle)
        async with OllamaModel("http://ollama:11434/", "qwen3.5:4b", transport=transport) as m:
            return [event async for event in m.stream(QUESTION)]

    return asyncio.run(run())


def test_sends_the_documented_request() -> None:
    fake = FakeOllama(ndjson(done()))
    collect(fake)
    [request] = fake.requests
    assert str(request.url) == "http://ollama:11434/api/chat"
    body = json.loads(request.content)
    assert body["model"] == "qwen3.5:4b"
    assert body["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Hello?"},
    ]
    assert body["stream"] is True
    assert body["think"] is False
    assert body["options"]["num_ctx"] == CONTEXT_TOKENS
    assert body["options"]["num_predict"] == MAX_REPLY_TOKENS


def test_replies_can_be_forced_into_a_shape() -> None:
    fake = FakeOllama(ndjson(done()))
    schema: dict[str, object] = {"type": "object"}

    async def run() -> None:
        transport = httpx2.MockTransport(fake.handle)
        async with OllamaModel(
            "http://ollama", "m", temperature=0, reply_schema=schema, transport=transport
        ) as model:
            await complete(model, QUESTION)

    asyncio.run(run())
    body = json.loads(fake.requests[0].content)
    assert body["format"] == schema
    assert body["options"]["temperature"] == 0


def test_text_arrives_in_pieces_then_token_counts() -> None:
    events = collect(FakeOllama(ndjson(part("Hel"), part(""), part("lo!"), done())))
    assert events == [
        TextDelta("Hel"),
        TextDelta("lo!"),
        Finished(input_tokens=12, output_tokens=3, truncated=False),
    ]


def test_complete_joins_the_pieces() -> None:
    fake = FakeOllama(ndjson(part("Bon"), part("jour"), done("length")))

    async def run() -> Completion:
        transport = httpx2.MockTransport(fake.handle)
        async with OllamaModel("http://ollama:11434", "m", transport=transport) as model:
            return await complete(model, QUESTION)

    assert asyncio.run(run()) == Completion("Bonjour", 12, 3, truncated=True)


def test_missing_model_says_how_to_download_it() -> None:
    reply = httpx2.Response(404, json={"error": "model 'qwen3.5:4b' not found"})
    with pytest.raises(ModelError, match=r"Run: ollama pull qwen3\.5:4b"):
        collect(FakeOllama(reply))


def test_ollama_not_running_says_so() -> None:
    with pytest.raises(ModelError, match="Is the Ollama app running"):
        collect(FakeOllama(httpx2.ConnectError("refused")))


def test_slow_model_times_out_cleanly() -> None:
    with pytest.raises(ModelError, match="too long"):
        collect(FakeOllama(httpx2.ReadTimeout("slow")))


def test_error_in_the_middle_of_a_stream_is_raised() -> None:
    reply = ndjson(part("Par"), {"error": "out of memory"})
    with pytest.raises(ModelError, match="out of memory"):
        collect(FakeOllama(reply))


def test_stream_that_ends_without_finishing_is_an_error() -> None:
    with pytest.raises(ModelError, match="without finishing"):
        collect(FakeOllama(ndjson(part("Half an ans"))))


def test_garbled_response_is_an_error() -> None:
    reply = httpx2.Response(200, content=b"<html>proxy error</html>\n")
    with pytest.raises(ModelError, match="valid JSON"):
        collect(FakeOllama(reply))


def test_other_failures_include_ollama_reason() -> None:
    reply = httpx2.Response(500, json={"error": "llama runner process has terminated"})
    with pytest.raises(ModelError, match=r"HTTP 500\): llama runner"):
        collect(FakeOllama(reply))


def test_a_busy_ollama_is_asked_again_and_then_given_up_on() -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    async def run(*replies: httpx2.Response) -> list[StreamEvent]:
        left = list(replies)
        transport = httpx2.MockTransport(lambda request: left.pop(0))
        async with OllamaModel("http://ollama", "m", transport=transport, sleep=sleep) as model:
            return [event async for event in model.stream(QUESTION)]

    busy = httpx2.Response(503, json={"error": "server busy"})
    assert asyncio.run(run(busy, busy, ndjson(part("Hi"), done())))[0] == TextDelta("Hi")
    assert len(waits) == 2
    with pytest.raises(ModelError, match="busy"):
        asyncio.run(run(*[busy] * BUSY_ATTEMPTS))
