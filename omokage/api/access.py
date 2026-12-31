import os
import secrets
from base64 import b64decode
from binascii import Error

from fastapi import HTTPException, Request
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from omokage.api.hosting import error
from omokage.api.security import request_token
from omokage.core.i18n import tr


def authorized(headers: Headers | dict[str, str], secret: bytes, supplied: str = "") -> bool:
    """Whether a request is allowed: its bearer or basic credential, or ``supplied`` (the cookie, the query), matches."""
    if not secret:
        return True
    header = headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    credential = supplied.encode()
    if not supplied and scheme.lower() == "bearer":
        credential = token.encode()
    elif not supplied and scheme.lower() == "basic":
        try:
            credential = b64decode(token, validate=True).partition(b":")[2]
        except Error:
            pass
    return secrets.compare_digest(secret, credential)


def _headers(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


class AccessToken:
    """When a token is configured, every request must carry it; the UI shell and its assets load without, so the page can ask for one."""

    def __init__(self, app: ASGIApp, token: str, prefix: str = "", *, collections: bool = False) -> None:
        self.app = app
        self.secret = token.encode()
        self.collections = collections
        base = "/" + prefix.strip("/") if prefix.strip("/") else ""
        self.sio = f"{base}/socket.io"
        self.collection_path = f"{base}/api/v1/collection/"
        # The shell itself (and its assets) load without a token; the API they call needs one.
        self.public = {f"{base}/", f"{base}/index.html"}
        self.public_assets = f"{base}/assets/"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = _headers(scope)
            path = scope.get("path", "")
            if scope["method"] in ("GET", "HEAD") and (path in self.public or path.startswith(f"{self.public_assets}")):
                await self.app(scope, receive, send)
                return
            if path.startswith(self.sio):
                # The socket authenticates in its own connect handler (the auth payload or the cookie).
                await self.app(scope, receive, send)
                return
            if self.collections and path.startswith(self.collection_path):
                # Scoped routes authenticate their own one-use ticket or session, never the global credential.
                await self.app(scope, receive, send)
                return
            credential = "" if self.collections else (request_token(headers, scope.get("query_string", b"")) or "")
            if not authorized(headers, self.secret, credential):
                response = error(401, tr("Unauthorized"))
                # A page navigation must reach the shell and its token dialog, not the browser's own prompt.
                wants_html = "text/html" in headers.get("accept", "")
                if headers.get("x-requested-with") != "Omokage" and not wants_html:
                    response.headers["WWW-Authenticate"] = 'Basic realm="Omokage"'
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def client_headers() -> dict[str, str]:
    token = os.getenv("OMOKAGE_ACCESS_TOKEN")
    return {"Authorization": "Bearer " + token} if token else {}


def local(request: Request) -> None:
    if not request.client or request.client.host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, tr("Local filesystem access requires a loopback connection"))
