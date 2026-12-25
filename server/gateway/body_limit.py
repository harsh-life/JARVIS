"""A size limit on every request body, applied before anything reads it.

FastAPI parses a JSON body before a route's dependencies run, so without this an
unauthenticated caller could make the server hold a body of any size. Voice
transcription is the one exception: it streams its audio after authentication,
under its own `voice` limit.
"""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from server.gateway.errors import AppError, app_error_handler
from shared.schemas.errors import ErrorCode

MAX_BODY_BYTES = 1024 * 1024
_MESSAGE = "the request body is larger than this server accepts"


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_bytes: int = MAX_BODY_BYTES,
                 exempt_paths: frozenset[str] = frozenset()) -> None:
        self._app = app
        self._max_bytes = max_bytes
        self._exempt = exempt_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in self._exempt:
            await self._app(scope, receive, send)
            return
        request = Request(scope)
        declared = request.headers.get("content-length", "")
        if declared.isascii() and declared.isdigit() and int(declared[:20]) > self._max_bytes:
            refusal = await app_error_handler(request, AppError(
                ErrorCode.VALIDATION_FAILED, _MESSAGE, details={"reason": "body_too_large"}))
            await refusal(scope, receive, send)
            return
        read = 0

        async def limited() -> Message:
            # A body sent without a length (chunked), counted as it arrives.
            nonlocal read
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body", b""))
                if read > self._max_bytes:
                    raise HTTPException(status_code=422, detail=_MESSAGE)
            return message

        await self._app(scope, limited, send)


__all__ = ["MAX_BODY_BYTES", "BodyLimitMiddleware"]
