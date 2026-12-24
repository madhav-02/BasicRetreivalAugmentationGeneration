"""Where Voyage is, and what went wrong when calling it, in words for the user. Shared by
embedding and reranking, so the same trouble always reads the same."""

import httpx2

API_URL = "https://api.voyageai.com/v1"

# These pass with time. Anything else needs something to be fixed first.
RATE_LIMITED = 429
OUTAGES = frozenset({500, 502, 503, 504})


def no_reply(error: httpx2.TransportError) -> str:
    """Never the error's own words, which could include the request."""
    if isinstance(error, httpx2.TimeoutException):
        return "Voyage took too long to respond. Try again in a few minutes."
    return (
        "Can't reach Voyage, which searches your documents. "
        "Check your internet connection and try again."
    )


def refused(status: int) -> str:
    if status in (401, 403):
        return f"Voyage rejected the API key (HTTP {status}). Check VOYAGE_API_KEY in .env."
    if status == RATE_LIMITED:
        return (
            f"Voyage's limit on requests per minute was reached (HTTP {status}). "
            "Wait a minute and try again."
        )
    if status in OUTAGES:
        return f"Voyage is having problems (HTTP {status}). Try again in a few minutes."
    return f"Voyage refused the request (HTTP {status})."
