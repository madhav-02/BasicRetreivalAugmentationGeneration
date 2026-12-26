import asyncio
import json

import httpx2
import pytest

from app.generation.gemini import ATTEMPTS, GeminiModel
from app.generation.llm import Finished, Message, ModelError, OllamaModel, StreamEvent, TextDelta
from app.generation.models import answer_model
from app.settings import get_settings

QUESTION = [Message("system", "Be brief."), Message("user", "Hello?")]
KEY = "secret-key"


def events(*items: dict[str, object]) -> httpx2.Response:
    lines = [f"event: {i['event_type']}\ndata: {json.dumps(i)}\n\n" for i in items]
    return httpx2.Response(200, content="".join(lines).encode())


def text(piece: str) -> dict[str, object]:
    return {"event_type": "step.delta", "index": 1, "delta": {"type": "text", "text": piece}}


def done(status: str = "completed") -> dict[str, object]:
    usage = {"total_input_tokens": 12, "total_output_tokens": 3, "total_thought_tokens": 4}
    return {
        "event_type": "interaction.completed",
        "interaction": {"status": status, "usage": usage},
    }


def refusal(status: int, code: str) -> httpx2.Response:
    return httpx2.Response(status, json={"error": {"code": code, "message": "zebras cost $45"}})


class FakeGemini:
    def __init__(self, *replies: httpx2.Response | Exception) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    def ask(self) -> list[StreamEvent]:
        async def run() -> list[StreamEvent]:
            async with GeminiModel(
                KEY,
                "gemini-m",
                url="https://gemini/v1beta",
                transport=httpx2.MockTransport(self.handle),
                sleep=self.sleep,
            ) as model:
                return [event async for event in model.stream(QUESTION)]

        return asyncio.run(run())


def test_sends_the_documented_request_and_keeps_nothing_at_google() -> None:
    fake = FakeGemini(events(done()))
    fake.ask()
    [request] = fake.requests
    assert str(request.url) == "https://gemini/v1beta/interactions"  # so without the key
    assert request.headers["x-goog-api-key"] == KEY
    body = json.loads(request.content)
    assert body["model"] == "gemini-m"
    assert body["system_instruction"] == "Be brief."
    assert body["input"] == "Hello?"
    assert body["store"] is False


def test_only_the_answer_is_shown_and_thinking_is_counted() -> None:
    thought = {"type": "thought_summary", "content": {"type": "text", "text": "Hmm"}}
    fake = FakeGemini(
        events(
            {"event_type": "interaction.created", "interaction": {"status": "in_progress"}},
            {"event_type": "step.delta", "index": 0, "delta": thought},
            text("Hel"),
            text("lo!"),
            done(),
        )
    )
    assert fake.ask() == [TextDelta("Hel"), TextDelta("lo!"), Finished(12, 7, truncated=False)]


def test_an_answer_that_ran_out_of_room_is_marked() -> None:
    assert FakeGemini(events(text("Hi"), done("incomplete"))).ask()[-1] == Finished(
        12, 7, truncated=True
    )


def test_a_busy_gemini_is_asked_again_and_then_given_up_on() -> None:
    busy = refusal(429, "rate_limit_exceeded")
    fake = FakeGemini(busy, refusal(503, "service_unavailable"), events(text("Hi"), done()))
    assert fake.ask()[0] == TextDelta("Hi")
    assert len(fake.waits) == 2
    with pytest.raises(ModelError, match="too many questions"):
        FakeGemini(*[busy] * ATTEMPTS).ask()


def test_trouble_after_the_question_was_taken_is_only_retried_before_the_answer_starts() -> None:
    overloaded: dict[str, object] = {
        "event_type": "error",
        "error": {"code": "service_unavailable"},
    }
    fake = FakeGemini(events(overloaded), events(text("Hi"), done()))
    assert fake.ask()[0] == TextDelta("Hi")
    assert len(fake.waits) == 1
    fake = FakeGemini(events(text("Par"), overloaded))
    with pytest.raises(ModelError, match="having problems"):
        fake.ask()
    assert not fake.waits


WRONG_KEY = [{"error": {"code": 400, "details": [{"reason": "API_KEY_INVALID"}]}}]
DAY_IS_FULL = {
    "error": {
        "code": 429,
        "status": "RESOURCE_EXHAUSTED",
        "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProject-FreeTier"}]}],
    }
}


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (httpx2.Response(400, json=WRONG_KEY), "Check GEMINI_API_KEY"),
        (refusal(401, "authentication"), "Check GEMINI_API_KEY"),
        (refusal(429, "quota_exceeded"), "per day"),
        (httpx2.Response(429, json=DAY_IS_FULL), "per day"),
        (refusal(404, "model_not_found"), "model_not_found"),
        (refusal(400, "safety"), "declined"),
        (httpx2.Response(400, content=b"<html>"), "HTTP 400"),
        (httpx2.ReadTimeout(KEY), "too long"),
        (httpx2.ConnectError(KEY), "Can't reach Gemini"),
        (events(text("Par"), {"event_type": "error", "error": {"code": "safety"}}), "declined"),
        (events(text("Half an ans")), "without finishing"),
        (events(done("failed")), "without finishing"),
        (events({"event_type": "step.delta"}), "can't be read"),
        (httpx2.Response(200, content=b"data: {oops\n\n"), "can't be read"),
    ],
)
def test_failures_are_explained_once_and_give_nothing_away(
    reply: httpx2.Response | Exception, message: str
) -> None:
    fake = FakeGemini(reply)
    with pytest.raises(ModelError, match=message) as error:
        fake.ask()
    assert not fake.waits
    assert KEY not in str(error.value)
    assert "zebras" not in str(error.value)


def test_the_name_decides_who_runs_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "answer_model", "gemini-3.5-flash-lite")
    assert isinstance(answer_model(), GeminiModel)
    monkeypatch.setattr(settings, "gemini_api_key", None)
    with pytest.raises(ModelError, match="GEMINI_API_KEY is not set"):
        answer_model()
    monkeypatch.setattr(settings, "answer_model", "qwen3.5:4b")
    assert isinstance(answer_model(), OllamaModel)
