"""Request size limit. The gateway has no login, so one huge body must not fill memory or disk."""

from app.errors import error_response

MAX_BODY = 1_000_000  # bytes; the largest normal request (a run's config) is far below this
MAX_DETECT_BODY = 2_000_000  # a 640 x 360 JPEG in base64 is about 150 KB


class BodySizeLimit:
    """Pure ASGI middleware: reads the body first, refuses it with 413 when it is too large."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = MAX_DETECT_BODY if scope["path"] == "/api/v1/detect" else MAX_BODY
        declared = dict(scope["headers"]).get(b"content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            return await self._refuse(scope, receive, send, limit)
        messages, size = [], 0
        while True:
            message = await receive()
            messages.append(message)
            size += len(message.get("body", b""))
            if size > limit:
                return await self._refuse(scope, receive, send, limit)
            if message["type"] != "http.request" or not message.get("more_body"):
                break

        async def replay():
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)

    async def _refuse(self, scope, receive, send, limit):
        response = error_response(413, "payload_too_large", f"Body lebih dari {limit // 1000} KB")
        await response(scope, receive, send)
