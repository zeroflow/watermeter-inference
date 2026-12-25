"""Pure-ASGI middleware that adds the security headers to every HTTP response.

It is the outermost middleware, so refusals of the login gate and unexpected errors carry the headers too.
"""

import logging
import re
from functools import lru_cache
from typing import Any

from starlette.datastructures import MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import config_utils, watermeter_service

logger = logging.getLogger(__name__)

# The only foreign source: the code editor of the config page. Limited to the package, because the CDN serves any other.
EDITOR_CDN = "https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/"

# scheme://host[:port]. Used with fullmatch, so no separator or line break can reach the header.
_ORIGIN = re.compile(config_utils.ORIGIN_PATTERN)

_POLICY = "; ".join(
    (
        "default-src 'self'",
        # Inline code: _theme.html sets the theme before the first paint, Monaco and htmx insert their own styles.
        f"script-src 'self' 'unsafe-inline' {EDITOR_CDN}",
        f"style-src 'self' 'unsafe-inline' {EDITOR_CDN}",
        f"font-src 'self' {EDITOR_CDN}",
        "img-src 'self' data:",
        "worker-src 'self' blob:",  # the editor starts its worker from a blob URL
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
    )
)


@lru_cache(maxsize=8)
def _frame_ancestors(entries: tuple[str, ...]) -> str:
    """Value of the frame-ancestors directive. Cached, so an unusable entry is logged once and not per request."""
    sources = ["'self'"]
    for entry in entries:
        if _ORIGIN.fullmatch(entry):
            sources.append(entry.rstrip("/"))
        else:
            logger.warning(
                f"Ignoring security.frame_ancestors entry {entry!r}: expected an origin such as "
                "http://homeassistant.local:8123"
            )
    return " ".join(sources)


def _configured_entries() -> tuple[str, ...]:
    """security.frame_ancestors of the running service, read per response so that a saved change applies at once."""
    try:
        section: Any = watermeter_service.get_service().config.get("security")
    except Exception:
        return ()  # no usable service or config: only the app itself may frame the UI
    entries = section.get("frame_ancestors") if isinstance(section, dict) else None
    if entries is None:
        return ()
    # A single origin written without a list is understood; anything else ends up in the warning.
    return tuple(str(entry) for entry in entries) if isinstance(entries, list) else (str(entries),)


def content_security_policy() -> str:
    """The Content-Security-Policy for the current configuration."""
    return f"{_POLICY}; frame-ancestors {_frame_ancestors(_configured_entries())}"


class SecurityHeadersMiddleware:
    """Adds the headers; see the module docstring."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                # Not no-referrer: browsers would then send "Origin: null" with forms, which the login gate refuses.
                headers["Referrer-Policy"] = "same-origin"
                headers["Content-Security-Policy"] = content_security_policy()
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            # Starlette answers unexpected errors outside all middleware, so without the headers. Answer here instead
            # and re-raise: it sends nothing once a response has started, and the server still logs the error.
            if not started:
                await PlainTextResponse("Internal Server Error", status_code=500)(scope, receive, send_with_headers)
            raise
