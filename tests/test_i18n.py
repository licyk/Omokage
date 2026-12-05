import os
import subprocess
import sys

import pytest

from omokage.core.i18n import detect_locale, system_locale


@pytest.mark.parametrize(("tag", "expected"), [("zh_Hant_TW.UTF-8", "zh-CN"), ("en-US", "en"), ("fr-FR", "en"), ("C", "en"), ("", "en")])
def test_detect_locale(tag, expected):
    assert detect_locale(tag) == expected


def test_cli_uses_system_locale_and_override(monkeypatch):
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setenv("LC_MESSAGES", "zh_CN.UTF-8")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("OMOKAGE_LOCALE", raising=False)
    assert system_locale() == "zh-CN"
    cmd = [sys.executable, "-m", "omokage", "--help"]
    # The command writes UTF-8 whatever the console is set to, so the output is read as UTF-8 and not as
    # the locale's own encoding, which on a Windows runner is cp1252.
    assert "在本地生成图片标签与描述" in subprocess.check_output(cmd, text=True, encoding="utf-8")
    assert "Local image tagging and captioning" in subprocess.check_output(cmd, text=True, encoding="utf-8", env={**os.environ, "OMOKAGE_LOCALE": "de"})
