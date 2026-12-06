"""Persistent service configuration, read outside the inference loop."""

import json
import logging
import os
import sqlite3
import tomllib
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

import tomli_w

from omokage.core.events import SettingsChanged, SettingsError
from omokage.core.i18n import tr
from omokage.core.notifications import Events
from omokage.core.record import field_names
from omokage.core.settings.models import EnginePolicy, Settings


def merge(base: dict, patch: dict) -> dict:
    result = base.copy()
    for key, value in patch.items():
        previous = result.get(key)
        result[key] = merge(previous, value) if isinstance(previous, dict) and isinstance(value, dict) else value
    return result


def environment_settings() -> dict:
    values = {}
    for name, raw in os.environ.items():
        if not name.startswith("OMOKAGE_"):
            continue
        parts = name.removeprefix("OMOKAGE_").lower().split("__")
        if parts[0] not in field_names(Settings):
            continue
        node = values
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        try:
            node[parts[-1]] = json.loads(raw)
        except ValueError:
            node[parts[-1]] = raw
    return values


def validate_settings(raw: dict) -> Settings:
    from omokage.core.inference.request import Options

    value = Settings.model_validate(raw)
    Options.model_validate(value.defaults)
    for name, data in value.engines.items():
        policy = EnginePolicy.model_validate(data)
        Options.model_validate(policy.defaults)
        if policy.host and policy.host not in value.hosts:
            raise ValueError(tr("Unknown remote host: {host}", host=policy.host))
        normalized = policy.model_dump(mode="json", exclude_unset=True)
        if policy.remote:
            normalized["remote"] = str(policy.remote).rstrip("/")
        value.engines[name] = normalized
    if bool(value.ssl_certfile) != bool(value.ssl_keyfile):
        raise ValueError(tr("Specify both a TLS certificate and a private key"))
    return value


def clean_toml(data: dict) -> dict:
    return {key: clean_toml(value) if isinstance(value, dict) else value for key, value in data.items() if value is not None}


def protect_overrides(patch: dict, stored: dict, overrides: dict, effective: dict) -> dict:
    result = patch.copy()
    for key, pin in overrides.items():
        if key not in result:
            continue
        if isinstance(pin, dict) and isinstance(result[key], dict):
            result[key] = protect_overrides(result[key], stored.get(key, {}), pin, effective.get(key, {}))
        elif result[key] != effective.get(key):
            raise ValueError(tr("Setting is pinned by deployment: {key}", key=key))
        elif key in stored:
            result[key] = stored[key]
        else:
            del result[key]
    return result


class Configuration:
    def __init__(self, path: Path, settings_path: Path | None = None, overrides: dict | None = None) -> None:
        from omokage.core.database import migrate

        migrate(path)
        self.path = path
        self.file = settings_path or Path(os.getenv("OMOKAGE_SETTINGS_FILE", path.parent / "settings.toml"))
        self.events = Events()
        self.lock = Lock()
        self.overrides = merge(environment_settings(), deepcopy(overrides or {}))
        with closing(sqlite3.connect(path)) as db, db:
            row = db.execute("SELECT value FROM configuration WHERE id=1").fetchone()
            if row:
                if not self.file.exists():
                    self.write(json.loads(row[0]))
                db.execute("DELETE FROM configuration WHERE id=1")
        self.stamp = self.signature()
        self.raw = self.read()
        self.value = validate_settings(merge(self.raw, self.overrides))

    def signature(self) -> tuple[int, int] | None:
        try:
            info = self.file.stat()
        except FileNotFoundError:
            return None
        return info.st_mtime_ns, info.st_size

    def read(self) -> dict:
        try:
            with self.file.open("rb") as stream:
                return tomllib.load(stream)
        except FileNotFoundError:
            return {}

    def write(self, raw: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        contents = tomli_w.dumps(clean_toml(raw))
        with NamedTemporaryFile("w", encoding="utf8", dir=self.file.parent, delete=False) as stream:
            stream.write(contents)
        Path(stream.name).replace(self.file)

    def reload(self) -> bool:
        with self.lock:
            stamp = self.signature()
            if stamp == self.stamp:
                return False
            self.stamp = stamp
            try:
                raw = self.read()
                value = validate_settings(merge(raw, self.overrides))
            except (ValueError, OSError) as exc:
                logging.getLogger(__name__).warning("settings.toml: %s", exc)
                self.events.publish(SettingsError(message=str(exc)))
                return False
            self.raw, self.value = raw, value
            self.events.publish(SettingsChanged(keys=list(raw)))
            return True

    def update(self, patch: dict) -> Settings:
        with self.lock:
            raw = self.read()
            effective = validate_settings(merge(raw, self.overrides))
            patch = protect_overrides(patch, raw, self.overrides, effective.model_dump(mode="json"))
            if "training" in patch and isinstance(patch["training"], dict):
                patch["training"] = merge(raw.get("training", {}), patch["training"])
            raw = clean_toml(raw | patch)
            value = validate_settings(merge(raw, self.overrides))
            self.write(raw)
            self.raw, self.value, self.stamp = raw, value, self.signature()
            self.events.publish(SettingsChanged(keys=list(patch)))
            return value


def data_root(data_dir: Path | None = None) -> Path:
    return data_dir or Path(os.getenv("OMOKAGE_DATA_DIR", Path.home() / ".local/share/omokage"))
