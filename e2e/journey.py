"""The whole journey through the running app: upload, ask, check the source, delete.

`make e2e` starts a separate copy of the app and runs this. Everything goes through the web
app's address, as it does from your browser, and on to the API, the worker and the database.
Only Voyage and Gemini are replaced (see providers.py), and no emails are sent. It needs
nothing but Python and Docker.
"""

import http.client
import http.cookiejar
import json
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

WEB = "http://127.0.0.1:3100"
HANDBOOK = Path(__file__).parents[1] / "apps/api/tests/fixtures/handbook.pdf"
# Keeps the login cookie, as a browser does.
BROWSER = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
)
READY_WITHIN_SECONDS = 180  # reading starts slowly on a small computer


def call(method, path, body=None, content_type="application/json"):
    """Returns the status, the kind of content, and the content."""
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    headers = {"content-type": content_type} if data else {}
    request = urllib.request.Request(WEB + path, data, headers, method=method)
    try:
        with BROWSER.open(request, timeout=60) as response:
            return response.status, response.headers.get_content_type(), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get_content_type(), error.read()


def get_json(path):
    status, _, content = call("GET", path)
    check(status == 200, f"GET {path} gave {status}: {content[:200]}")
    return json.loads(content)


def check(ok, problem):
    if not ok:
        sys.exit(f"FAILED: {problem}")


def upload(path):
    edge = "e2e-edge"
    head = (
        f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    )
    body = head.encode() + path.read_bytes() + f"\r\n--{edge}--\r\n".encode()
    return call("POST", "/api/documents", body, f"multipart/form-data; boundary={edge}")


def ask(question, conversation=None):
    """Returns the ids of the question, the pieces of text, and the finished answer."""
    body = {"question": question}
    if conversation:
        body["conversation_id"] = conversation
    status, kind, content = call("POST", "/api/ask", body)
    check((status, kind) == (200, "text/event-stream"), f"asking gave {status} {kind}")
    events = []
    for block in content.decode().replace("\r\n", "\n").split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line[1:])
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    names = [name for name, _ in events]
    check(names[:1] == ["saved"] and names[-1:] == ["done"], f"unexpected events: {events}")
    return events[0][1], [d["text"] for n, d in events if n == "text"], events[-1][1]


def confirm_emails():
    """Straight in the test copy's database, because it can't send any."""
    statement = "UPDATE users SET email_verified_at = now()"
    psql = ["psql", "-U", "rag", "-d", "rag", "-qc", statement]
    subprocess.run(["docker", "compose", "-p", "rag-e2e", "exec", "-T", "db", *psql], check=True)


def step(name):
    print(f"- {name}", flush=True)


def main():
    step("nothing opens without a login")
    _, _, page = call("GET", "/")
    check(b"Create an account" in page, "visitors don't see the landing page")
    _, _, page = call("GET", "/?view=documents")
    check(b"Username" in page, "visitors aren't sent to the login page")
    check(call("GET", "/api/documents")[0] == 401, "visitors can list the documents")

    step("the Google button leads to Google")
    _, _, page = call("GET", "/login")
    check(b"Continue with Google" in page, "there is no Google button")
    web = http.client.HTTPConnection(urllib.parse.urlsplit(WEB).netloc)
    web.request("GET", "/api/auth/google")
    reply = web.getresponse()
    there = reply.getheader("location", "")
    check(there.startswith("https://accounts.google.com/"), f"it leads to {there!r}")
    check("google-login=" in reply.getheader("set-cookie", ""), "it can't recognise you after")

    step("an account can be made, left and entered again")
    account = {"username": "sam", "email": "sam@example.com", "password": secrets.token_urlsafe()}
    status, _, content = call("POST", "/api/auth/signup", account)
    check(status == 201, f"signing up gave {status}: {content[:200]}")
    check(call("POST", "/api/auth/logout")[0] == 204, "it couldn't log out")
    check(call("GET", "/api/documents")[0] == 401, "it is still logged in")
    wrong = account | {"password": "not the password"}
    check(call("POST", "/api/auth/login", wrong)[0] == 401, "a wrong password was accepted")
    check(call("POST", "/api/auth/login", account)[0] == 200, "it couldn't log in")

    step("nothing opens before the email is confirmed")
    check(call("GET", "/api/documents")[0] == 403, "an unconfirmed account can list documents")
    confirm_emails()

    step("the page opens and reaches the API")
    _, _, page = call("GET", "/")
    check(b"Connected" in page, "the page doesn't say Connected")
    with urllib.request.urlopen(WEB) as response:
        policy = response.headers.get("content-security-policy", "")
    check("frame-ancestors 'none'" in policy, "the page has no content security policy")
    check(get_json("/api/documents") == [], "the test copy should start without documents")

    step("a PDF is uploaded, read and indexed")
    status, _, content = upload(HANDBOOK)
    check(status == 201, f"uploading gave {status}: {content[:200]}")
    document = json.loads(content)["id"]
    check(upload(HANDBOOK)[0] == 409, "the same file was accepted twice")
    deadline = time.monotonic() + READY_WITHIN_SECONDS
    while True:
        [state] = get_json("/api/documents")
        if state["status"] in ("ready", "failed"):
            break
        check(time.monotonic() < deadline, f"still {state['status']} after a long wait")
        time.sleep(1)
    check(state["status"] == "ready", f"indexing failed: {state['error']}")
    check(state["page_count"] == 3, f"it has {state['page_count']} pages instead of 3")

    step("a question is answered, with the page it came from")
    asked, pieces, answer = ask("How many days of annual leave do full-time staff receive?")
    conversation, message = asked["conversation_id"], asked["message_id"]
    check("25 days" in answer["text"] and answer["found"], f"wrong answer: {answer['text']}")
    check(len(pieces) > 1, "the answer didn't arrive piece by piece")
    source = answer["citations"][0]
    check(source["document_id"] == document, "the source is a different document")
    check(source["filename"] == "handbook.pdf", f"the source is called {source['filename']}")
    check(source["page_start"] == 1, f"the source is on page {source['page_start']}")
    check("25 days of annual leave" in source["text"], "the source doesn't say this")

    step("the source can be opened")
    picture = f"/api/messages/{message}/citations/{source['number']}/pages/1"
    status, kind, content = call("GET", picture)
    check((status, kind[:6]) == (200, "image/"), f"the page's picture gave {status} {kind}")
    status, _, content = call("GET", f"/api/documents/{document}/file")
    check(status == 200 and content == HANDBOOK.read_bytes(), "the file isn't what was uploaded")

    step("a follow-up is understood from the question before it")
    _, _, answer = ask("When do they expire?", conversation)
    check("31 March" in answer["text"], f"wrong answer: {answer['text']}")

    step("a question the document can't answer is refused")
    _, _, answer = ask("Who painted the Mona Lisa?", conversation)
    check(not answer["found"] and not answer["citations"], f"it answered: {answer['text']}")

    step("the chat is still there after a reload, with how it was answered")
    saved = get_json(f"/api/conversations/{conversation}")["messages"]
    check(len(saved) == 3, f"{len(saved)} questions were saved instead of 3")
    check("25 days" in saved[0]["answer"], "the answer wasn't saved")
    status, _, page = call("GET", f"/answers/{message}")
    check(status == 200 and b"handbook.pdf" in page, f"the answer's own page gave {status}")

    step("someone else sees none of it")
    other = {"username": "alex", "email": "alex@example.com", "password": secrets.token_urlsafe()}
    check(call("POST", "/api/auth/logout")[0] == 204, "it couldn't log out")
    check(call("POST", "/api/auth/signup", other)[0] == 201, "a second account can't be made")
    confirm_emails()
    check(get_json("/api/documents") == [], "they see someone else's documents")
    check(get_json("/api/conversations") == [], "they see someone else's chats")
    for path in (f"documents/{document}/file", f"conversations/{conversation}", picture[5:]):
        check(call("GET", f"/api/{path}")[0] == 404, f"they can open {path}")
    for path in (f"documents/{document}", f"conversations/{conversation}"):
        check(call("DELETE", f"/api/{path}")[0] == 404, f"they can delete {path}")
    _, _, answer = ask("How many days of annual leave do full-time staff receive?")
    check(not answer["found"], f"it answered from someone else's document: {answer['text']}")
    call("POST", "/api/auth/logout")
    check(call("POST", "/api/auth/login", account)[0] == 200, "it couldn't log in again")

    step("deleting the document removes it everywhere")
    check(call("DELETE", f"/api/documents/{document}")[0] == 204, "it couldn't be deleted")
    check(get_json("/api/documents") == [], "it is still listed")
    check(call("GET", f"/api/documents/{document}/file")[0] == 404, "its file is still there")
    check(call("GET", picture)[0] == 404, "its pages can still be seen")
    saved = get_json(f"/api/conversations/{conversation}")["messages"][0]
    check(all(c["text"] == "" for c in saved["citations"]), "its text is still in the chat")
    _, _, answer = ask("How many days of annual leave do full-time staff receive?")
    check(not answer["found"], f"it still answers from it: {answer['text']}")

    step("so does deleting a chat")
    check(call("DELETE", f"/api/conversations/{conversation}")[0] == 204, "it couldn't be deleted")
    check(call("GET", f"/api/conversations/{conversation}")[0] == 404, "it is still there")
    print("The whole journey works.")


if __name__ == "__main__":
    main()
