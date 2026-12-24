"""Gives every request an ID, and logs one line when it is finished."""

import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logs import request_context

logger = logging.getLogger(__name__)

HEADER = "x-request-id"
MAX_PATH_LENGTH = 200


class RequestLogMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status: int | None = None

        with request_context(Headers(scope=scope).get(HEADER)) as request_id:

            async def send_with_id(message: Message) -> None:
                nonlocal status
                if message["type"] == "http.response.start":
                    status = message["status"]
                    MutableHeaders(scope=message)[HEADER] = request_id
                await send(message)

            try:
                await self.app(scope, receive, send_with_id)
            finally:
                # Docker asks for /health all the time, so only a problem is worth a line.
                if scope["path"] != "/health" or status != 200:
                    # Not the part after "?", which could hold anything.
                    path = scope["path"][:MAX_PATH_LENGTH]
                    logger.info(
                        "%s %s",
                        scope["method"],
                        path,
                        extra={
                            "fields": {
                                "status": status,
                                "ms": round((time.perf_counter() - started) * 1000),
                            }
                        },
                    )
