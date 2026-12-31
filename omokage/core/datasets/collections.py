"""Short-lived embedded collection authority, independent of global application authentication."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import stat
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from time import monotonic

from omokage.core.errors import DomainError

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff"}
TICKET_TTL = 60
SESSION_TTL = 600
SNAPSHOT_TTL = 300
MAX_SESSIONS = 64
MAX_PER_SCOPE = 8
MAX_SNAPSHOTS = 24
MAX_IMAGES = 20_000
MAX_ENTRIES = 100_000
MAX_DEPTH = 64
SCAN_SECONDS = 12
MAX_BYTES = 64 * 1024 * 1024
MAX_RUN_IMAGES = 2000


def fail(code: str, status: int, message: str) -> DomainError:
    return DomainError(code, status, message)


@dataclass(frozen=True)
class CollectionGroup:
    key: str
    identity: str
    label: str
    paths: tuple[Path, ...]
    unavailable_reason: str = ""


@dataclass(frozen=True)
class Scope:
    group: CollectionGroup
    generation: str


@dataclass
class Grant:
    scope: Scope
    expires: float


@dataclass(frozen=True)
class Root:
    root_id: str
    label: str
    configured: Path
    resolved: Path


@dataclass(frozen=True)
class Entry:
    image_id: str
    root: Root
    relative: Path
    fingerprint: tuple[int, int, int, int]

    @property
    def path(self) -> Path:
        return self.root.resolved / self.relative

    def view(self) -> dict:
        return {
            "imageId": self.image_id,
            "name": self.relative.name,
            "rootId": self.root.root_id,
            "rootLabel": self.root.label,
            "relativeDisplayPath": self.relative.as_posix(),
            "size": self.fingerprint[2],
        }

    def check(self) -> Path:
        try:
            if self.root.configured.resolve(strict=True) != self.root.resolved:
                raise OSError()
            actual = self.path.resolve(strict=True)
            if actual != self.path or not actual.is_relative_to(self.root.resolved) or fingerprint(actual.stat()) != self.fingerprint:
                raise OSError()
            return actual
        except (OSError, RuntimeError) as exc:
            raise fail("image_changed", 409, "The selected image changed. Refresh the collection.") from exc

    def read(self) -> bytes:
        path = self.check()
        if self.fingerprint[2] > MAX_BYTES:
            raise fail("image_too_large", 422, "The image exceeds the per-image byte limit.")
        try:
            with path.open("rb") as stream:
                if fingerprint(os.fstat(stream.fileno())) != self.fingerprint:
                    raise OSError()
                data = stream.read(MAX_BYTES + 1)
                if len(data) != self.fingerprint[2] or fingerprint(os.fstat(stream.fileno())) != self.fingerprint:
                    raise OSError()
        except OSError as exc:
            raise fail("image_changed", 409, "The selected image changed. Refresh the collection.") from exc
        return data


def fingerprint(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@dataclass
class Snapshot:
    snapshot_id: str
    scope: Scope
    roots: list[Root]
    images: tuple[Entry, ...]
    issues: list[dict[str, str]]
    complete: bool
    expires: float
    lookup: dict[str, Entry] = field(init=False)
    cursors: dict[str, tuple[str, str, int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.lookup = {entry.image_id: entry for entry in self.images}


class Collections:
    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self.lock = RLock()
        self.clock = clock
        self.secret = secrets.token_bytes(32)
        self.groups: dict[str, Scope] = {}
        self.available = False
        self.tickets: dict[str, Grant] = {}
        self.sessions: dict[str, Grant] = {}
        self.snapshots: dict[str, Snapshot] = {}
        self.runs: dict[str, tuple[Scope, tuple[tuple[str, str], ...], Callable[[], None]]] = {}
        self.submissions: dict[tuple[str, str], str] = {}

    def opaque(self, *parts: str) -> str:
        return hmac.new(self.secret, "\0".join(parts).encode(), hashlib.sha256).hexdigest()

    def pause(self) -> None:
        with self.lock:
            self.available = False

    def replace(self, groups: Iterable[CollectionGroup]) -> None:
        supplied = {}
        for group in groups:
            if not group.key or not group.identity or group.key in supplied or any(not path.is_absolute() for path in group.paths):
                raise ValueError("Invalid collection group")
            supplied[group.key] = group
        with self.lock:
            next_groups = {}
            for key, group in supplied.items():
                previous = self.groups.get(key)
                next_groups[key] = previous if previous and previous.group == group else Scope(group, secrets.token_urlsafe(16))
            self.groups = next_groups
            self.available = True
            self._prune()

    def _current(self, scope: Scope) -> bool:
        return self.groups.get(scope.group.key) == scope

    def validate(self, scope: Scope) -> None:
        with self.lock:
            if not self._current(scope):
                raise fail("collection_revoked", 401, "The collection is no longer available. Reopen this instance.")
            if not self.available:
                raise fail("collection_paused", 503, "The collection is waiting for its current directory information. Retry shortly.")

    def _prune(self) -> None:
        now = self.clock()
        self.tickets = {token: g for token, g in self.tickets.items() if g.expires > now and self._current(g.scope)}
        self.sessions = {token: g for token, g in self.sessions.items() if g.expires > now and self._current(g.scope)}
        self.snapshots = {key: value for key, value in self.snapshots.items() if value.expires > now and self._current(value.scope)}
        for run_id, (scope, _, stop) in list(self.runs.items()):
            if not self._current(scope):
                stop()
                del self.runs[run_id]
        self.submissions = {key: run for key, run in self.submissions.items() if run in self.runs}

    def _budget(self, grants: dict[str, Grant], scope: Scope) -> None:
        if len(grants) >= MAX_SESSIONS or sum(g.scope == scope for g in grants.values()) >= MAX_PER_SCOPE:
            raise fail("collection_capacity", 429, "Too many active collection views. Close a view and retry later.")

    def issue(self, key: str, identity: str) -> str:
        with self.lock:
            self._prune()
            scope = self.groups.get(key)
            if scope is None or scope.group.identity != identity:
                raise fail("collection_revoked", 401, "The instance collection is no longer available.")
            self.validate(scope)
            self._budget(self.tickets, scope)
            token = secrets.token_urlsafe(32)
            self.tickets[token] = Grant(scope, self.clock() + TICKET_TTL)
            return token

    def exchange(self, ticket: str) -> str:
        with self.lock:
            self._prune()
            grant = self.tickets.get(ticket)
            if grant is None:
                raise fail("collection_credential", 401, "The collection entry ticket is missing or expired.")
            self.validate(grant.scope)
            self._budget(self.sessions, grant.scope)
            del self.tickets[ticket]
            token = secrets.token_urlsafe(32)
            self.sessions[token] = Grant(grant.scope, self.clock() + SESSION_TTL)
            return token

    def authorize(self, token: str) -> Scope:
        with self.lock:
            self._prune()
            grant = self.sessions.get(token)
            if grant is None:
                raise fail("collection_credential", 401, "The collection view is no longer authorized. Reopen this instance.")
            self.validate(grant.scope)
            grant.expires = self.clock() + SESSION_TTL
            return grant.scope

    def snapshot(self, scope: Scope, snapshot_id: str | None) -> Snapshot:
        self.validate(scope)
        with self.lock:
            self._prune()
            if snapshot_id:
                snap = self.snapshots.get(snapshot_id)
                if snap is None or snap.scope != scope:
                    raise fail("collection_snapshot", 409, "The collection snapshot expired. Refresh and select again.")
                return snap
        snap = self.scan(scope)
        with self.lock:
            self.validate(scope)
            self._prune()
            if len(self.snapshots) >= MAX_SNAPSHOTS:
                self.snapshots.pop(next(iter(self.snapshots)))
            self.snapshots[snap.snapshot_id] = snap
        return snap

    def scan(self, scope: Scope) -> Snapshot:
        roots, images, issues = [], [], []
        seen_files = set()
        deadline = monotonic() + SCAN_SECONDS
        remaining = MAX_ENTRIES
        complete = True
        if scope.group.unavailable_reason:
            issues.append({"rootId": "", "rootLabel": "", "code": scope.group.unavailable_reason})
        for index, configured in enumerate(scope.group.paths):
            root_id = self.opaque(scope.generation, str(index), str(configured))
            label = configured.name or f"Root {index + 1}"
            try:
                resolved = configured.resolve(strict=True)
                if not resolved.is_dir():
                    raise OSError()
            except (OSError, RuntimeError):
                complete = False
                issues.append({"rootId": root_id, "rootLabel": label, "code": "root_unavailable"})
                continue
            root = Root(root_id, label, configured, resolved)
            roots.append(root)
            stack = [(resolved, 0)]
            while stack:
                self.validate(scope)
                if monotonic() > deadline or remaining <= 0 or len(images) >= MAX_IMAGES:
                    complete = False
                    issues.append({"rootId": root_id, "rootLabel": label, "code": "scan_limit"})
                    break
                folder, depth = stack.pop()
                if depth > MAX_DEPTH:
                    complete = False
                    issues.append({"rootId": root_id, "rootLabel": label, "code": "scan_depth"})
                    continue
                try:
                    with os.scandir(folder) as listing:
                        for entry in listing:
                            remaining -= 1
                            if monotonic() > deadline or remaining < 0 or len(images) >= MAX_IMAGES:
                                complete = False
                                issues.append({"rootId": root_id, "rootLabel": label, "code": "scan_limit"})
                                stack.clear()
                                break
                            if entry.name.startswith("."):
                                continue
                            path = Path(entry.path)
                            try:
                                info = entry.stat(follow_symlinks=False)
                                if entry.is_symlink() or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                                    continue
                                if stat.S_ISDIR(info.st_mode):
                                    stack.append((path, depth + 1))
                                    continue
                                if not stat.S_ISREG(info.st_mode) or path.suffix.lower() not in IMAGE_SUFFIXES:
                                    continue
                                if path.resolve(strict=True) != path:
                                    continue
                                # Windows DirEntry.stat omits inode and device for regular files.
                                info = path.stat(follow_symlinks=False)
                                if not stat.S_ISREG(info.st_mode):
                                    continue
                                key = (info.st_dev, info.st_ino) if info.st_ino else str(path)
                                if key in seen_files:
                                    continue
                                seen_files.add(key)
                                relative = path.relative_to(resolved)
                                images.append(Entry(self.opaque(scope.generation, str(resolved), relative.as_posix()), root, relative, fingerprint(info)))
                            except (OSError, RuntimeError):
                                complete = False
                                issues.append({"rootId": root_id, "rootLabel": label, "code": "entry_unavailable"})
                except OSError:
                    complete = False
                    issues.append({"rootId": root_id, "rootLabel": label, "code": "root_unreadable"})
            if not complete and (monotonic() > deadline or remaining <= 0 or len(images) >= MAX_IMAGES):
                break
        issues = [dict(values) for values in dict.fromkeys(tuple(sorted(issue.items())) for issue in issues)]
        images.sort(key=lambda e: (e.root.root_id, e.relative.as_posix().casefold(), e.relative.as_posix()))
        return Snapshot(secrets.token_urlsafe(24), scope, roots, tuple(images), issues, complete, self.clock() + SNAPSHOT_TTL)

    def page(self, snap: Snapshot, q: str, root: str, cursor: str | None, limit: int) -> dict:
        self.validate(snap.scope)
        q = q.casefold().strip()
        if root and not any(r.root_id == root for r in snap.roots):
            raise fail("collection_root", 404, "Unknown collection root.")
        with self.lock:
            offset = 0
            if cursor:
                value = snap.cursors.get(cursor)
                if value is None or value[:2] != (q, root):
                    raise fail("collection_cursor", 409, "The collection cursor is not valid for this search.")
                offset = value[2]
            filtered = [e for e in snap.images if (not root or e.root.root_id == root) and q in e.relative.as_posix().casefold()]
            page = filtered[offset : offset + limit]
            next_cursor = None
            if offset + limit < len(filtered):
                next_cursor = self.opaque(snap.snapshot_id, q, root, str(offset + limit))
                if len(snap.cursors) >= MAX_ENTRIES:
                    snap.cursors.clear()
                snap.cursors[next_cursor] = (q, root, offset + limit)
            return {
                "snapshotId": snap.snapshot_id,
                "items": [e.view() for e in page],
                "nextCursor": next_cursor,
                "total": len(filtered),
                "collectionTotal": len(snap.images),
                "complete": snap.complete,
                "issues": snap.issues,
                "roots": [{"rootId": r.root_id, "label": r.label} for r in snap.roots],
                "label": snap.scope.group.label,
            }
