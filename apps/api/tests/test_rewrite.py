import asyncio

import pytest

from app.generation.rewrite import (
    MAX_ANSWER_LENGTH,
    Exchange,
    build_messages,
    standalone_question,
)
from tests.test_answer import ScriptedModel

LEAVE = Exchange("How much leave do I get?", "25 days a year [1][2].")


def rewrite(model: ScriptedModel, question: str, *history: Exchange) -> str:
    return asyncio.run(standalone_question(model, question, history))


def test_a_first_question_is_left_alone_without_asking_the_model() -> None:
    model = ScriptedModel("unused")
    assert rewrite(model, "How much leave?") == "How much leave?"
    assert model.received == []


def test_a_follow_up_is_rewritten() -> None:
    model = ScriptedModel('"How much leave do\npart-time staff get?"')
    assert rewrite(model, "And part-time?", LEAVE) == "How much leave do part-time staff get?"


@pytest.mark.parametrize("model", [ScriptedModel(""), ScriptedModel("So, well", truncated=True)])
def test_an_unusable_rewrite_falls_back_to_what_was_typed(model: ScriptedModel) -> None:
    assert rewrite(model, "And part-time?", LEAVE) == "And part-time?"


def test_the_model_sees_the_recent_conversation_only() -> None:
    old = Exchange("Ancient question", "Ancient answer")
    long = Exchange("Long one", "x" * MAX_ANSWER_LENGTH + "END")
    [_, message] = build_messages("And part-time?", [old, LEAVE, LEAVE, long])
    assert "Ancient" not in message.content
    assert "Assistant: 25 days a year ." in message.content  # citations mean nothing here
    assert "END" not in message.content
    assert "Last question: And part-time?" in message.content
