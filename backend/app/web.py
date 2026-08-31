"""The built web client, for deployments that run everything in one container.

In development Vite serves the client and proxies /api here instead.
"""

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send
from starlette.websockets import WebSocketClose

API_PREFIXES = ("api", "health")


class SinglePageApp(StaticFiles):
    """Serves the build. Any other path is one of the client's own routes, so gets index.html."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":  # a socket to a path the API does not have
            await WebSocketClose()(scope, receive, send)
            return
        await super().__call__(scope, receive, send)

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            # An unknown API path must stay a 404, not turn into a page
            if exc.status_code != 404 or path.split("/")[0] in API_PREFIXES:
                raise
            return await super().get_response("index.html", scope)
