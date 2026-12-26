from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.conversations import MAX_TITLE_LENGTH, make_title
from app.generation.llm import ModelError
from app.main import app
from app.settings import get_settings
from tests.test_answer import ScriptedModel
from tests.test_ask import REWRITER, BrokenMidway, Use, parse, use
from tests.test_hybrid import QuestionEmbedder
from tests.test_search import EXPENSES, library

__all__ = ["library", "use"]  # fixtures, used by name

pytestmark = pytest.mark.usefixtures("library", "clean")


def run_sql(statement: str) -> None:
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        connection.execute(text(statement))
    engine.dispose()


@pytest.fixture
def clean(database: None) -> Iterator[None]:
    yield
    run_sql("TRUNCATE conversations CASCADE")


def ask(client: TestClient, question: str, conversation_id: str | None = None) -> dict[str, Any]:
    """Asks, and returns the ids the question was saved under."""
    body = {"question": question, "conversation_id": conversation_id}
    [(name, saved), *_] = parse(client.post("/ask", json=body).text)
    assert name == "saved"
    return saved


def read(client: TestClient, conversation_id: str) -> dict[str, Any]:
    response = client.get(f"/conversations/{conversation_id}")
    assert response.status_code == 200
    result: dict[str, Any] = response.json()
    return result


def test_a_conversation_survives_a_restart(use: Use, login: dict[str, str]) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    with TestClient(app, cookies=login) as client:
        saved = ask(client, "What about taxis?")
    with TestClient(app, cookies=login) as restarted:
        conversation = read(restarted, saved["conversation_id"])
    assert conversation["title"] == "What about taxis?"
    [message] = conversation["messages"]
    assert message["id"] == saved["message_id"]
    assert (message["question"], message["answer"]) == ("What about taxis?", "Up to $45 [1].")
    assert message["found"] is True
    [citation] = message["citations"]
    assert (citation["number"], citation["filename"]) == (1, "handbook.pdf")
    assert (citation["page_start"], citation["text"]) == (2, "Taxis up to $45")


def test_a_conversation_remembers_its_documents(
    client: TestClient,
    use: Use,
    library: dict[str, UUID],
) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Not there."))
    policy = str(library["policy.pdf"])
    body = {"question": "Taxis?", "document_ids": [policy, str(uuid4())]}
    [(_, saved), *_] = parse(client.post("/ask", json=body).text)
    # The other one doesn't exist, as if it was deleted since.
    assert read(client, saved["conversation_id"])["document_ids"] == [policy]

    ask(client, "And in all of them?", saved["conversation_id"])
    assert read(client, saved["conversation_id"])["document_ids"] == []


def test_a_follow_up_is_understood_from_the_conversation(client: TestClient, use: Use) -> None:
    embedder = QuestionEmbedder(EXPENSES)
    model = use(embedder, ScriptedModel("Up to $45 [1]."))
    saved = ask(client, "Which trips are paid?")
    assert REWRITER.received == []  # nothing came before it
    assert (
        ask(client, "And taxis?", saved["conversation_id"])["conversation_id"]
        == (saved["conversation_id"])
    )
    [rewriting] = REWRITER.received
    assert "User: Which trips are paid?" in rewriting[1].content
    assert embedder.calls[-1][0] == ["What can I claim for taxis?"]
    assert "Question: What can I claim for taxis?" in model.received[-1][1].content
    messages = read(client, saved["conversation_id"])["messages"]
    assert [m["question"] for m in messages] == ["Which trips are paid?", "And taxis?"]


def test_a_failed_answer_keeps_the_question_but_is_not_history(
    client: TestClient, use: Use
) -> None:
    use(QuestionEmbedder(EXPENSES), BrokenMidway(ModelError("Lost the connection")))
    saved = ask(client, "Taxis?")
    [message] = read(client, saved["conversation_id"])["messages"]
    assert (message["question"], message["answer"], message["citations"]) == ("Taxis?", None, [])
    ask(client, "Taxis?", saved["conversation_id"])
    assert REWRITER.received == []


def test_trying_again_replaces_only_an_unanswered_question(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), BrokenMidway(ModelError("Lost the connection")))
    failed = ask(client, "Taxis?")
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))

    def try_again(message_id: str) -> str:
        body = {
            "question": "Taxis?",
            "conversation_id": failed["conversation_id"],
            "retry_of": message_id,
        }
        [(_, saved), *_] = parse(client.post("/ask", json=body).text)
        new_id: str = saved["message_id"]
        return new_id

    def shown() -> list[str]:
        return [m["id"] for m in read(client, failed["conversation_id"])["messages"]]

    answered = try_again(failed["message_id"])
    assert shown() == [answered]
    second = try_again(answered)
    assert shown() == [answered, second]  # an answer is never replaced


def test_renaming_keeps_the_order(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Yes [1]."))
    first, second = (ask(client, q)["conversation_id"] for q in ("First?", "Second?"))
    renamed = client.patch(f"/conversations/{first}", json={"title": " Taxi\n rules "})
    assert (renamed.status_code, renamed.json()["title"]) == (200, "Taxi rules")
    listed = client.get("/conversations").json()
    assert [(c["id"], c["title"]) for c in listed] == [(second, "Second?"), (first, "Taxi rules")]

    for bad in ("  ", "x" * (MAX_TITLE_LENGTH + 1)):
        assert client.patch(f"/conversations/{first}", json={"title": bad}).status_code == 422
    assert client.patch(f"/conversations/{uuid4()}", json={"title": "Hi"}).status_code == 404


def test_pinning_and_unpinning(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Yes [1]."))
    chat = ask(client, "First?")["conversation_id"]

    def listed() -> list[tuple[str, bool]]:
        return [(c["title"], c["pinned"]) for c in client.get("/conversations").json()]

    assert listed() == [("First?", False)]
    for pinned in (True, False):
        changed = client.patch(f"/conversations/{chat}", json={"pinned": pinned})
        assert changed.status_code == 200
        assert listed() == [("First?", pinned)]  # the name stays
    assert client.patch(f"/conversations/{chat}", json={}).status_code == 422


def test_the_last_used_conversation_is_listed_first(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Yes [1]."))
    first = ask(client, "First?")["conversation_id"]
    second = ask(client, "Second?")["conversation_id"]
    assert [c["id"] for c in client.get("/conversations").json()] == [second, first]
    ask(client, "More?", first)
    assert [c["id"] for c in client.get("/conversations").json()] == [first, second]


def test_deleting_removes_one_conversation(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Yes [1]."))
    doomed, kept = (ask(client, q)["conversation_id"] for q in ("Bye?", "Stay?"))
    assert client.delete(f"/conversations/{doomed}").status_code == 204
    assert client.get(f"/conversations/{doomed}").status_code == 404
    assert client.delete(f"/conversations/{doomed}").status_code == 404
    assert [c["id"] for c in client.get("/conversations").json()] == [kept]


def test_asking_in_a_deleted_conversation_says_so(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("unused"))
    body = {"question": "Hello?", "conversation_id": str(uuid4())}
    [(name, data)] = parse(client.post("/ask", json=body).text)
    assert name == "error"
    assert "was deleted" in data["message"]


def test_an_answer_outlives_its_document(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    saved = ask(client, "Taxis?")
    run_sql("DELETE FROM documents")
    [message] = read(client, saved["conversation_id"])["messages"]
    [citation] = message["citations"]
    assert (citation["document_id"], citation["filename"]) == (None, "handbook.pdf")


def test_titles_are_short_and_on_one_line() -> None:
    assert make_title(" How much\nleave? ") == "How much leave?"
    title = make_title("word " * 50)
    assert title.endswith("word…")
    assert len(title) <= MAX_TITLE_LENGTH
    assert len(make_title("x" * 500)) == MAX_TITLE_LENGTH


def test_feedback_is_stored_with_its_answer(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    saved = ask(client, "Taxis?")
    url = f"/conversations/messages/{saved['message_id']}/feedback"

    def stored() -> tuple[bool | None, str | None]:
        [message] = read(client, saved["conversation_id"])["messages"]
        return message["helpful"], message["feedback_note"]

    assert stored() == (None, None)
    assert client.put(url, json={"helpful": False, "note": " Old\x00 rate "}).status_code == 204
    assert stored() == (False, "Old rate")
    assert client.put(url, json={"helpful": True}).status_code == 204
    assert stored() == (True, None)
    assert client.put(url, json={"helpful": None, "note": "ignored"}).status_code == 204
    assert stored() == (None, None)


def test_only_finished_answers_take_feedback(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), BrokenMidway(ModelError("Lost the connection")))
    for message_id in (ask(client, "Taxis?")["message_id"], uuid4()):
        url = f"/conversations/messages/{message_id}/feedback"
        assert client.put(url, json={"helpful": True}).status_code == 404


def test_someone_elses_chat_does_not_exist_for_you(
    client: TestClient, stranger: TestClient, use: Use
) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    saved = ask(client, "Taxis?")
    chat = f"/conversations/{saved['conversation_id']}"
    message = f"/conversations/messages/{saved['message_id']}"

    assert stranger.get("/conversations").json() == []
    for response in (
        stranger.get(chat),
        stranger.patch(chat, json={"title": "Mine now"}),
        stranger.delete(chat),
        stranger.put(f"{message}/feedback", json={"helpful": False}),
        stranger.get(f"{message}/trace"),
        stranger.get(f"{message}/citations/1/pages/1"),
    ):
        assert response.status_code == 404
        assert "Taxis" not in response.text

    body = {"question": "What was said?", "conversation_id": saved["conversation_id"]}
    [(name, data)] = parse(stranger.post("/ask", json=body).text)
    assert (name, "deleted" in data["message"]) == ("error", True)

    [mine] = client.get("/conversations").json()
    assert mine["title"] == "Taxis?"
    [only] = read(client, saved["conversation_id"])["messages"]
    assert only["helpful"] is None
