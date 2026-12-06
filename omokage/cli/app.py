"""Build and run the Omokage command line."""

import sys

from omokage.cli import compat

compat.install()

import typer

from omokage.cli.client import connection_options
from omokage.cli.commands import datasets, experiments, jobs, manage
from omokage.cli.commands.api import api
from omokage.cli.commands.inspect import inspect
from omokage.cli.commands.models import attention, devices, doctor, download, models, readiness, remove, runtime, unload, verify
from omokage.cli.commands.server import agent, webui
from omokage.cli.factory import register, shared_options, typer_factory


def get_app() -> typer.Typer:
    app = typer_factory("Local image tagging and captioning.")
    app.callback()(shared_options)
    register(app, "api", api)
    register(app, "attention", attention)
    register(app, "devices", devices)
    register(app, "download", download)
    register(app, "doctor", doctor)
    register(app, "readiness", readiness)
    register(app, "verify", verify)
    register(app, "inspect", inspect)
    register(app, "models", models, "List model revisions, options and local availability.")
    register(app, "remove", remove)
    register(app, "runtime", runtime)
    register(app, "unload", unload)
    register(app, "webui", webui, "Serve the API and installed workbench.")
    register(app, "agent", agent, "Run a remote image inference agent.")

    management = typer_factory("Manage jobs, datasets, training and deployment.")
    management.callback()(connection_options)
    register(management, "download", manage.download_batch, "Download models and shared assets.")
    register(management, "storage", manage.storage, "Check and repair storage.")
    register(management, "settings", manage.settings, "Read or update service settings.")
    app.add_typer(management, name="manage")

    job = typer_factory("Inspect and control scheduled work.")
    register(job, "list", jobs.list_jobs, "List jobs.")
    register(job, "status", jobs.status, "Show job status.")
    register(job, "log", jobs.log, "Read the job log.")
    register(job, "clear-log", jobs.clear_log, "Clear the job log.")
    register(job, "retry", jobs.retry, "Retry a job.")
    register(job, "cancel", jobs.cancel, "Cancel a job.")
    register(job, "clear", jobs.clear, "Remove job records.")
    management.add_typer(job, name="jobs")

    dataset = typer_factory("Manage image datasets and annotations.")
    register(dataset, "project", datasets.project, "Create a project.")
    register(dataset, "list", datasets.list_datasets, "List projects or datasets in a project.")
    register(dataset, "create", datasets.create, "Create a dataset.")
    register(dataset, "import", datasets.import_folder, "Import images from a folder.")
    register(dataset, "upload", datasets.upload, "Upload one image.")
    register(dataset, "prepare", datasets.prepare, "Prepare a dataset.")
    register(dataset, "review", datasets.review, "Save a reviewed caption.")
    register(dataset, "report", datasets.report, "Show the dataset report.")
    management.add_typer(dataset, name="datasets")

    experiment = typer_factory("Plan, run and inspect training experiments.")
    register(experiment, "list", experiments.list_experiments, "List training experiments.")
    register(experiment, "create", experiments.create_experiment, "Create a training experiment.")
    register(experiment, "methods", experiments.methods, "List training methods for a model.")
    register(experiment, "plan", experiments.plan, "Show the experiment plan.")
    register(experiment, "run", experiments.run, "Run experiment stages.")
    register(experiment, "metrics", experiments.metrics, "Show experiment metrics.")
    management.add_typer(experiment, name="experiments")
    return app


def _speak_utf8() -> None:
    """Write UTF-8 whatever the console is set to, so a translated message always reaches the reader.

    A Windows console is often cp1252 even when the interface is Chinese: printing there would end the
    command with a UnicodeEncodeError, and replacing the characters would print the wrong thing.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    _speak_utf8()
    get_app()()
