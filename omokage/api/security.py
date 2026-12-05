"""Where an access token may come from: a bearer header, the workbench's cookie, or a query parameter."""

from http.cookies import SimpleCookie
from urllib.parse import parse_qs

TOKEN_COOKIE = "omokage_token"


def request_token(headers: dict[str, str], query: bytes = b"") -> str | None:
    """The token a request carries, from the ``Authorization`` header, the cookie or ``?token=``."""
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    cookie_header = headers.get("cookie", "")
    if cookie_header:
        cookie: SimpleCookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
        except Exception:
            cookie = SimpleCookie()
        if TOKEN_COOKIE in cookie:
            return cookie[TOKEN_COOKIE].value
    values = parse_qs(query.decode("latin-1")).get("token")
    return values[0] if values else None
