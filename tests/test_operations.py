import sqlite3
import tomllib

import pytest

from omokage.core.database import migrate
from omokage.core.datasets.service import Datasets
from omokage.core.datasets.storage import reconcile
from omokage.core.settings.service import Configuration


def test_settings_migration_and_overlay(tmp_path, monkeypatch):
    db_path = tmp_path / "runs.sqlite3"
    migrate(db_path)
    with sqlite3.connect(db_path) as db:
        db.execute("""INSERT INTO configuration VALUES(1,'{"micro_batch":3,"training":{"seed":10}}')""")
    monkeypatch.setenv("OMOKAGE_TRAINING__SEED", "11")
    config = Configuration(db_path, overrides={"training": {"batch_size": 2}})
    assert (config.value.micro_batch, config.value.training.seed, config.value.training.batch_size) == (3, 11, 2)
    with pytest.raises(ValueError):
        config.update({"training": {"batch_size": 3}})
    config.update({"training": {"batch_size": 2, "checkpoint_interval": 5}})
    assert tomllib.loads(config.file.read_text())["training"] == {"seed": 10, "checkpoint_interval": 5}
    config.file.write_text("[")
    assert not config.reload() and config.value.micro_batch == 3
    config.file.write_text("micro_batch = 4")
    assert config.reload() and config.value.micro_batch == 4


def test_reconcile_renamed_and_ambiguous_images(tmp_path, red_image):
    db_path = tmp_path / "runs.sqlite3"
    migrate(db_path)
    data = Datasets(db_path)
    with data.db() as db:
        db.execute("INSERT INTO projects VALUES('p','project')")
        db.execute("INSERT INTO datasets VALUES('d','p','dataset')")
    with red_image.open("rb") as stream:
        item = data.add_image("d", red_image.name, stream)
    folder = tmp_path / "backup"
    folder.mkdir()
    path = data.images / item["id"]
    path.rename(folder / "renamed")
    duplicate = folder / "duplicate"
    duplicate.write_bytes(red_image.read_bytes())
    report = reconcile(data, [folder], None, None, fix=True, prune=True)
    assert len(report["files"][0]["candidates"]) == 2 and not path.exists()
    duplicate.unlink()
    assert reconcile(data, [folder], None, None, fix=True, prune=False)["fixed"] == 1
    assert path.read_bytes() == red_image.read_bytes()
