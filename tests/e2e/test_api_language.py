import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest


@pytest.mark.e2e
@pytest.mark.parametrize(("language", "expected", "message"), [("zh-Hant", "zh-CN", "未知任务"), ("en", "en", "Unknown run"), ("ja", "en", "Unknown run")])
def test_api_language(live_server, language, expected, message):
    with pytest.raises(HTTPError) as failure:
        urlopen(Request(live_server + "/api/v1/runs/missing", headers={"Accept-Language": language}))
    assert failure.value.headers["Content-Language"] == expected
    assert json.load(failure.value)["detail"] == message
