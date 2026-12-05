from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from omokage.core.i18n import current_locale, detect_locale


def request_locale(header: str) -> str:
    if not header:
        return current_locale.get()
    candidates = []
    for entry in header.split(","):
        tag, _, weight = entry.strip().partition(";")
        try:
            quality = float(weight.strip().removeprefix("q=")) if weight else 1
        except ValueError:
            continue
        if 0 < quality <= 1:
            candidates.append((quality, tag.strip()))
    return detect_locale(max(candidates, key=lambda item: item[0])[1]) if candidates else "en"


class ApiLanguage:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        language = request_locale(Headers(scope=scope).get("accept-language", ""))
        token = current_locale.set(language)

        async def send_localized(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Language"] = language
                headers.add_vary_header("Accept-Language")
            await send(message)

        try:
            await self.app(scope, receive, send_localized)
        finally:
            current_locale.reset(token)
