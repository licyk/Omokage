import json
from functools import cache
from importlib.metadata import EntryPoint, entry_points

from packaging.requirements import Requirement

from omokage.core.errors import DomainError
from omokage.core.i18n import tr
from omokage.core.version import current_version


@cache
def plugins() -> dict[str, EntryPoint]:
    return {entry.name: entry for entry in entry_points(group="omokage.engines")}


@cache
def descriptor(engine: str) -> dict:
    entry = plugins().get(engine)
    if not entry or not entry.dist:
        return {}
    data = json.loads(entry.dist.read_text("omokage-models.json") or "{}")
    requirement = next((r for raw in entry.dist.requires or [] if (r := Requirement(raw)).name.lower() == "omokage"), None)
    return data | {"version": entry.dist.version, "compatible": not requirement or current_version() in requirement.specifier}


def enabled(engine: str, settings: dict, model: str = "") -> dict:
    meta = descriptor(engine)
    if not settings.get("enabled", True):
        raise DomainError("engine_disabled", 422, tr("Engine disabled: {engine}", engine=engine))
    if not meta.get("compatible", True):
        raise ValueError(tr("Incompatible engine version: {engine}", engine=engine))
    if meta.get("licence_key") and settings.get("accepted_licence") != meta["licence_key"]:
        raise DomainError("licence_required", 422, tr("Engine licence acceptance required: {key}", key=meta["licence_key"]))
    variant = meta.get("variant_licences", {}).get(model, {})
    if (key := variant.get("key")) and settings.get("accepted_variants", {}).get(model) != key:
        raise DomainError("licence_required", 422, tr("Engine licence acceptance required: {key}", key=key))
    return meta
