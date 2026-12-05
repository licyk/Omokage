import re

import pytest

from omokage.core.i18n import tr
from omokage.core.inference.sidecar import Sidecar


def test_review_merge_and_conflict(tmp_path):
    path = tmp_path / "nested/caption.txt"
    target = Sidecar.select(path, "overwrite")
    target.save("blue hair", ", ", True)
    assert path.read_bytes() == b"blue hair\n"
    declined = Sidecar.select(path, "append", lambda path, text: False)
    assert declined.save("smile", ", ", False)["write_status"] == "declined"
    merge = Sidecar.select(path, "append")
    assert merge.save("smile", ", ", False)["merged_text"] == "blue hair, smile"
    with pytest.raises(ValueError, match=re.escape(tr("Caption changed after inspection: {path}", path=path))):
        merge.save("eyes", ", ", False)
    assert path.read_bytes() == b"blue hair, smile"
