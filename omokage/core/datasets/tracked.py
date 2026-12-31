"""An embedding application's current groups of image folders.

A group is a view, not ownership of files. Replacing the list does not touch the
filesystem or Omokage's saved configuration.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TrackedFolderGroup:
    id: str
    label: str
    paths: tuple[Path, ...]


class TrackedFolders:
    def __init__(self) -> None:
        self.groups: tuple[TrackedFolderGroup, ...] = ()

    def replace(self, groups: Iterable[TrackedFolderGroup]) -> None:
        snapshot = []
        seen = set()
        for group in groups:
            if not group.id or group.id in seen:
                raise ValueError("Tracked folder group IDs must be nonempty and unique")
            paths = tuple(dict.fromkeys(Path(path).expanduser() for path in group.paths))
            if any(not path.is_absolute() for path in paths):
                raise ValueError("Tracked folders must be absolute paths")
            snapshot.append(TrackedFolderGroup(group.id, group.label, paths))
            seen.add(group.id)
        # One immutable snapshot, read by HTTP workers while the embedding application replaces it.
        self.groups = tuple(snapshot)

    def snapshot(self, group_id: str | None = None) -> tuple[TrackedFolderGroup, ...]:
        groups = self.groups
        return groups if group_id is None else tuple(group for group in groups if group.id == group_id)
