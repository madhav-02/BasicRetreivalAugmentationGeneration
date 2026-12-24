"""Writes logs that can be searched: one JSON object per line, each with the request's ID.

Every request gets an ID, and the background job it starts carries the same one. So one
upload can be followed from the browser's request to the moment it is ready.

Logs never hold keys, questions or text from documents. Log ids and numbers, not contents.
An error's own message can quote anything, so only its type and where it happened are kept.

To read them: make logs, or make logs ID=... with the id of a request, document or answer.
"""

import json
import logging
import re
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from traceback import extract_tb
from uuid import uuid4

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

# An ID that comes from outside is only used if it looks like one.
REQUEST_ID = re.compile(r"[0-9a-f-]{8,36}")

# Libraries that are given document text could repeat it in a message, so theirs are left out.
READERS = ("docling", "rapidocr", "RapidOCR", "markdown_it", "pypdfium2", "pdfminer")

# These say what they are doing at INFO. Other libraries are only heard when something is wrong.
TALKERS = ("app", "httpx2", "procrastinate", "uvicorn")

MAX_FRAMES = 12


def current_request_id() -> str | None:
    return _request_id.get()


@contextmanager
def request_context(request_id: str | None = None) -> Iterator[str]:
    """Everything logged inside carries this ID, or a new one if it isn't usable."""
    if request_id is None or not REQUEST_ID.fullmatch(request_id):
        request_id = uuid4().hex
    token = _request_id.set(request_id)
    try:
        yield request_id
    finally:
        _request_id.reset(token)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "service": self.service,
        }
        if request_id := current_request_id():
            line["request"] = request_id
        if record.name.split(".")[0] in READERS:
            line["message"] = f"Message from {record.name}, line {record.lineno}"
        else:
            line["message"] = record.getMessage().strip()
        # Added by our own code, like logger.info("Indexed", extra={"fields": {"pages": 3}}).
        line.update(getattr(record, "fields", {}))
        if record.exc_info and (error := record.exc_info[1]):
            line["error"], line["at"] = _describe(error)
        return json.dumps(line, ensure_ascii=False, default=str)


def _describe(error: BaseException) -> tuple[str, list[str]]:
    """The types of the error and what caused it, and the lines of code it came through."""
    types: list[str] = []
    seen: set[int] = set()
    cause: BaseException | None = error
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        inside = ""
        if isinstance(cause, BaseExceptionGroup):
            inside = f" ({', '.join(type(e).__name__ for e in cause.exceptions)})"
        types.append(type(cause).__name__ + inside)
        cause = cause.__cause__ or (None if cause.__suppress_context__ else cause.__context__)
    frames = [
        f"{'/'.join(Path(f.filename).parts[-3:])}:{f.lineno} {f.name}"
        for f in extract_tb(error.__traceback__)[-MAX_FRAMES:]
    ]
    return " from ".join(types), frames


def configure_logging(service: str) -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        if type(handler) is logging.StreamHandler:  # set up by a command-line tool
            root.removeHandler(handler)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(service))
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    for name in TALKERS:
        logging.getLogger(name).setLevel(logging.INFO)
    # Uvicorn has its own handlers. Its line for each request is replaced by ours.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = name != "uvicorn.access"


def readable(lines: Iterable[str], wanted: str = "") -> Iterator[str]:
    """Log lines for people. With `wanted`, only the requests in which that ID appears."""
    entries = []
    for text in lines:
        try:
            entry = json.loads(text)
        except ValueError:
            continue  # such as a progress bar
        if isinstance(entry, dict) and "time" in entry:
            entries.append((entry, text))
    if wanted:
        requests = {e.get("request") for e, text in entries if wanted in text} - {None}
        entries = [(e, t) for e, t in entries if wanted in t or e.get("request") in requests]
    # The time is written so that sorting it as text puts it in order.
    for entry, _ in sorted(entries, key=lambda item: item[0]["time"]):
        time = datetime.fromisoformat(entry.pop("time")).astimezone()
        level, service = entry.pop("level", ""), entry.pop("service", "")
        request, message = entry.pop("request", "") or "", entry.pop("message", "")
        frames = entry.pop("at", [])
        details = "  ".join(f"{key}={value}" for key, value in entry.items())
        mark = "" if level == "info" else f"{level.upper()}: "
        start = f"{time:%b %d %H:%M:%S}.{time.microsecond // 1000:03} {service:6} {request[:8]:8}"
        yield f"{start}  {mark}{message}{'  ' + details if details else ''}"
        yield from (f"    {frame}" for frame in frames)


if __name__ == "__main__":
    for shown in readable(sys.stdin, sys.argv[1] if len(sys.argv) > 1 else ""):
        print(shown)
