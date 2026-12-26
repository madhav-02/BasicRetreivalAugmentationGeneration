"""Stands in for Voyage and Gemini during the end-to-end test, so it is free and always the same.

It answers the same requests in the same format. Its "models" only compare words, which is
enough to find the right passage in a small document and to quote a sentence from it.
"""

import json
import math
import re
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "e2e-not-a-real-key"
DIMENSIONS = 1024
NOT_FOUND = "I couldn't find the answer to that in your documents."
COMMON = set(
    "a an and are be by do does for from get how i in is it many much of on or the to what".split()
)


def words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in COMMON}


def embedding(text):
    vector = [0.0] * DIMENSIONS
    for word in words(text) or {"empty"}:
        vector[zlib.crc32(word.encode()) % DIMENSIONS] += 1.0
    length = math.sqrt(sum(x * x for x in vector))
    return [x / length for x in vector]


def rewrite(prompt):
    """Says what "they" are, but only if the conversation about them was sent along."""
    last = re.search(r"^Last question: (.*)$", prompt, re.MULTILINE)[1]
    knows = re.search(r"^User: .*annual leave", prompt, re.MULTILINE)
    return last.replace("they", "unused days") if knows else last


def answer(prompt):
    """The sentence that shares the most words with the question, and where it was."""
    question = words(prompt.rsplit("Question: ", 1)[1])
    best = (1, NOT_FOUND)  # one word in common is too little to call an answer
    for number, passage in re.findall(
        r'<passage number="(\d+)">\n(.*?)\n</passage>', prompt, re.DOTALL
    ):
        text = passage.split("\n\n", 1)[1]
        for sentence in re.split(r"(?<=\.)\s+|\n", text):
            shared = len(question & words(sentence))
            if shared > best[0]:
                best = (shared, f"{sentence.strip()} [{number}]")
    return best[1]


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if KEY not in (self.headers["x-goog-api-key"], (self.headers["authorization"] or "")[7:]):
            return self.reply({"detail": "wrong key"}, 401)
        if self.path == "/v1beta/interactions":
            return self.write(body)
        if self.path == "/v1/embeddings":
            texts = body["input"]
            data = [{"index": i, "embedding": embedding(t)} for i, t in enumerate(texts)]
        elif self.path == "/v1/rerank":
            texts, question = body["documents"], words(body["query"])
            data = [
                {"index": i, "relevance_score": len(question & words(t)) / (len(question) or 1)}
                for i, t in enumerate(texts)
            ]
        else:
            return self.reply({"detail": "no such address"}, 404)
        return self.reply(
            {"data": data, "usage": {"total_tokens": sum(len(t) // 4 for t in texts)}}
        )

    def write(self, body):
        rewriting = "Rewrite the user's" in body["system_instruction"]
        text = (rewrite if rewriting else answer)(body["input"])
        # Word by word, as a real model writes.
        events = [
            {"event_type": "step.delta", "index": 0, "delta": {"type": "text", "text": piece}}
            for piece in re.findall(r"\S+\s*", text)
        ]
        usage = {"total_input_tokens": 100, "total_output_tokens": 20}
        finished = {"status": "completed", "usage": usage}
        events.append({"event_type": "interaction.completed", "interaction": finished})
        self.reply(b"".join(b"data: " + json.dumps(event).encode() + b"\n\n" for event in events))

    def do_GET(self):
        self.reply({"status": "ok"})

    def reply(self, content, status=200):
        data = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()  # noqa: S104
