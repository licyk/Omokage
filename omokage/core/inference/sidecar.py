"""Local, opt-in caption exports. Browser uploads never acquire a writable path."""

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, Self

from omokage.core.i18n import tr

Policy = Literal["skip", "fill_empty", "overwrite", "prepend", "append"]


@dataclass
class Sidecar:
    path: Path
    policy: Policy
    previous: bytes | None
    review: Callable[[Path, str], bool] | None = None

    @classmethod
    def select(cls, path: Path, policy: Policy, review: Callable[[Path, str], bool] | None = None) -> Self:
        return cls(path, policy, path.read_bytes() if path.exists() else None, review)

    @property
    def skipped(self) -> bool:
        return self.previous is not None and (self.policy == "skip" or self.policy == "fill_empty" and bool(self.previous.strip()))

    def save(self, text: str, separator: str, newline: bool) -> dict[str, str]:
        existing = self.previous.decode("utf-8").strip() if self.previous else ""
        if existing and self.policy in ("prepend", "append"):
            pieces = (existing, text) if self.policy == "append" else (text, existing)
            text = separator.join(p for p in pieces if p)
        status = {"merged_text": text, "sidecar": str(self.path)}
        if self.review and not self.review(self.path, text):
            return {**status, "write_status": "declined"}
        current = self.path.read_bytes() if self.path.exists() else None
        if current != self.previous:
            raise ValueError(tr("Caption changed after inspection: {path}", path=self.path))
        encoded = (text + ("\n" if newline else "")).encode()
        if encoded != current:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                tmp = Path(stream.name)
                try:
                    stream.write(encoded)
                    stream.close()
                    os.replace(tmp, self.path)
                finally:
                    tmp.unlink(missing_ok=True)
        return {**status, "write_status": "saved", "sidecar_sha256": hashlib.sha256(encoded).hexdigest(), "sidecar_size": str(len(encoded))}
