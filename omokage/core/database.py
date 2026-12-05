"""State database migrations, run once when a service opens its state directory."""

import sqlite3
from contextlib import closing
from pathlib import Path

MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS configuration(id INTEGER PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS client_state(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS presets(name TEXT PRIMARY KEY,options TEXT);
    CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, status TEXT, model TEXT, total INTEGER, options TEXT);
    CREATE TABLE IF NOT EXISTS model_settings(model TEXT PRIMARY KEY, attention TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS items(run_id TEXT, item_id INTEGER, result TEXT, PRIMARY KEY(run_id,item_id));
    CREATE TABLE IF NOT EXISTS scheduled(id TEXT PRIMARY KEY,kind TEXT,model TEXT,status TEXT,waiting_for TEXT,priority INTEGER,error TEXT,resources TEXT);
    CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,folder TEXT,files TEXT);
    CREATE TABLE IF NOT EXISTS job_log(id TEXT,seq INTEGER,event TEXT, PRIMARY KEY(id,seq));
    CREATE TABLE IF NOT EXISTS favourites(id TEXT,item INTEGER,PRIMARY KEY(id,item));
    CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS datasets(id TEXT PRIMARY KEY,project TEXT REFERENCES projects(id),name TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS samples(id TEXT PRIMARY KEY,dataset TEXT REFERENCES datasets(id),name TEXT,caption TEXT,reviewed INTEGER);
    CREATE TABLE IF NOT EXISTS training(id TEXT PRIMARY KEY,dataset TEXT REFERENCES datasets(id),options TEXT,status TEXT,artifact TEXT,error TEXT);
    CREATE TABLE IF NOT EXISTS training_steps(job TEXT,step INTEGER,loss REAL,PRIMARY KEY(job,step));
    CREATE TABLE IF NOT EXISTS training_metrics(job TEXT,stage TEXT,step INTEGER,metrics TEXT,PRIMARY KEY(job,stage,step));
    CREATE TABLE IF NOT EXISTS trained_models(job TEXT PRIMARY KEY,model TEXT);
    CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY,definition TEXT,prepared TEXT);
    CREATE TABLE IF NOT EXISTS experiment_runs(experiment TEXT,signature TEXT,job TEXT PRIMARY KEY);
    """,
    """
    ALTER TABLE runs ADD COLUMN archived INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE items ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE items ADD COLUMN title TEXT;
    ALTER TABLE samples ADD COLUMN source TEXT NOT NULL DEFAULT '';
    ALTER TABLE samples ADD COLUMN licence TEXT NOT NULL DEFAULT '';
    ALTER TABLE samples ADD COLUMN training_excludes TEXT NOT NULL DEFAULT '[]';
    """,
    """
    ALTER TABLE scheduled ADD COLUMN created_at TEXT;
    ALTER TABLE scheduled ADD COLUMN started_at TEXT;
    ALTER TABLE scheduled ADD COLUMN finished_at TEXT;
    ALTER TABLE scheduled ADD COLUMN origin TEXT;
    ALTER TABLE scheduled ADD COLUMN request TEXT;
    ALTER TABLE scheduled ADD COLUMN result TEXT;
    ALTER TABLE scheduled ADD COLUMN step TEXT;
    CREATE TABLE task_log(job TEXT,seq INTEGER PRIMARY KEY,line TEXT);
    CREATE INDEX task_log_job ON task_log(job,seq);
    """,
    """
    CREATE TABLE training_stages(job TEXT,experiment TEXT,stage TEXT,signature TEXT,status TEXT,artifact TEXT,error TEXT,PRIMARY KEY(job,stage));
    CREATE INDEX training_stage_lookup ON training_stages(experiment,stage,signature);
    CREATE TABLE training_peaks(profile TEXT PRIMARY KEY, bytes INTEGER);
    """,
    """ALTER TABLE samples ADD COLUMN annotation TEXT;""",
    """ALTER TABLE samples ADD COLUMN size INTEGER; ALTER TABLE samples ADD COLUMN sha256 TEXT;""",
    """ALTER TABLE runs ADD COLUMN seconds REAL;
    ALTER TABLE samples ADD COLUMN image_missing INTEGER NOT NULL DEFAULT 0;
    CREATE INDEX samples_dataset ON samples(dataset);
    CREATE TABLE run_samples(run_id TEXT, item_id INTEGER, sample TEXT REFERENCES samples(id) ON DELETE CASCADE, PRIMARY KEY(run_id,item_id));
    CREATE INDEX candidates_by_sample ON run_samples(sample);""",
    """ALTER TABLE samples ADD COLUMN excluded INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE run_samples ADD COLUMN signature TEXT;
    ALTER TABLE jobs ADD COLUMN digests TEXT;
    CREATE INDEX samples_digest ON samples(dataset,sha256);
    CREATE INDEX training_metrics_job ON training_metrics(job);
    CREATE TABLE validation_outputs(job TEXT,stage TEXT,sample TEXT,name TEXT,text TEXT,error TEXT,PRIMARY KEY(job,stage,sample));""",
)


def migrate(path: Path) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError(f"Unsupported Omokage database version {version}")
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            for statement in script.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute(f"PRAGMA user_version={number}")
