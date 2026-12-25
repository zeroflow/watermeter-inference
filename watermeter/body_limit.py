"""Pure-ASGI middleware that limits the size of request bodies.

The bytes are counted as the app receives them, so the limit holds with a missing or wrong Content-Length. It runs
inside the login gate: anonymous requests are refused there without reading their body. The open login and setup forms
have a smaller limit of their own (``routes/auth.py``).
"""

import logging

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .log_text import one_line

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 10 * 1024 * 1024
MAX_ZIP_BYTES = 200 * 1024 * 1024  # the file alone; checked exactly by the upload route
UPLOAD_PATH = "/api/training-data/upload"
_FORM_OVERHEAD = 64 * 1024  # boundaries, headers and fields around the uploaded file


class BodyTooLarge(Exception):
    """Raised into the app when it reads beyond the limit."""


def _limit(path: str) -> tuple[int, str]:
    """Most bytes accepted for ``path`` and the message for a larger body."""
    if path == UPLOAD_PATH:
        return MAX_ZIP_BYTES + _FORM_OVERHEAD, f"ZIP file too large (max {MAX_ZIP_BYTES // 1024**2} MB)"
    return MAX_BODY_BYTES, f"Request body too large (max {MAX_BODY_BYTES // 1024**2} MB)"


def _declared_length(scope: Scope) -> int:
    """Content-Length, or 0 if it is missing or unusable: the body is counted anyway."""
    try:
        return int(Headers(scope=scope).get("content-length", "0"))
    except ValueError:
        return 0


class BodyLimitMiddleware:
    """Refuses oversized bodies with 413; see the module docstring."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit, message = _limit(scope["path"])
        if _declared_length(scope) > limit:
            await self._refuse(scope, receive, send, message)
            return

        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            if received <= limit:
                event = await receive()
                received += len(event.get("body", b""))
                if received <= limit:
                    return event
            raise BodyTooLarge(message)

        async def guarded_send(event: Message) -> None:
            nonlocal started
            # Routes turn the exception into an answer of their own (400 or 500), which is replaced below
            if received > limit and not started:
                return
            started = True
            await send(event)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except BodyTooLarge:
            pass
        if received > limit and not started:
            await self._refuse(scope, receive, send, message)

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, message: str) -> None:
        logger.warning(one_line(f"Refused {scope['method']} {scope['path']}: {message}"))
        response: Response
        if scope["path"].startswith("/api/"):
            # The page scripts show "message"; the ZIP upload shows "detail"
            response = JSONResponse({"success": False, "message": message, "detail": message}, status_code=413)
        else:
            response = PlainTextResponse(message, status_code=413)
        await response(scope, receive, send)
