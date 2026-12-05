"""Application messages for the terminal and the current API request."""

import json
import locale
import os
from contextvars import ContextVar
from functools import cache
from pathlib import Path


def detect_locale(tag: str) -> str:
    language = tag.lower().split(".", 1)[0].replace("_", "-").partition("-")[0]
    return "zh-CN" if language in ("zh", "chinese", "chinese (simplified)", "chinese (traditional)") else "en"


def system_locale() -> str:
    override = os.environ.get("OMOKAGE_LOCALE")
    if override and override != "auto":
        return detect_locale(override)
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if tag := os.environ.get(key):
            return detect_locale(tag)
    return detect_locale(locale.getlocale()[0] or "")


SYSTEM_LOCALE = system_locale()
current_locale = ContextVar("omokage_locale", default=SYSTEM_LOCALE)


@cache
def chinese_messages() -> dict[str, str]:
    return json.loads(Path(__file__).with_name("zh-CN.json").read_text(encoding="utf-8"))


def tr(message: str, **values: object) -> str:
    if current_locale.get() == "zh-CN":
        message = chinese_messages().get(message, message)
    return message.format(**values) if values else message
