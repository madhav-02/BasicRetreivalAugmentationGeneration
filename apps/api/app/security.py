"""Keeps other websites away from this API, which runs on your own computer.

The web app calls the API from its server, so no browser needs to reach the API directly.
Two kinds of browser request are refused:

- Requests from another website. Any page you visit can make your browser send a form to
  127.0.0.1, and browsers send simple forms without asking the API first. Browsers mark
  where a request came from with the Origin and Sec-Fetch-Site headers; requests from
  any origin other than the API's own are refused.
- Requests addressed to an unexpected host name. A malicious site can point its own name
  at 127.0.0.1 ("DNS rebinding"), and the browser would then let it read the replies.
  Its host name is still in the request, so only known names are accepted.

Opening the API in a browser yourself, such as its /docs page, still works.
"""

from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.settings import get_settings

# How browsers label a request sent by a page on a different site.
CROSS_SITE = frozenset({"cross-site", "same-site"})


def _hostname(host: str) -> str:
    """The name part of a Host header, without its port."""
    if host.startswith("["):  # an IPv6 address such as [::1]:8000
        return host.split("]", 1)[0] + "]"
    return host.rsplit(":", 1)[0].lower()


def refusal(headers: Headers) -> str | None:
    """Why this request is refused, or None to let it through."""
    host = headers.get("host", "")
    if _hostname(host) not in get_settings().allowed_hosts:
        return "Unknown host"
    origin = headers.get("origin")
    if origin is not None:
        # Only the API's own pages, such as /docs, may call it from a browser.
        return None if urlsplit(origin).netloc.lower() == host.lower() else "Cross-site request"
    if headers.get("sec-fetch-site") in CROSS_SITE:
        return "Cross-site request"
    return None


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            reason = refusal(Headers(scope=scope))
            if reason is not None:
                status = 400 if reason == "Unknown host" else 403
                await PlainTextResponse(reason, status_code=status)(scope, receive, send)
                return
        await self.app(scope, receive, send)
