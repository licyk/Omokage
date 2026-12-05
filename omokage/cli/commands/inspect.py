import json
from pathlib import Path

import typer

from omokage.core.errors import DomainError, exit_status
from omokage.core.i18n import tr
from omokage.core.inference.request import DEFAULT_PROMPT, Attention, Backend, Device, Dtype, Options
from omokage.core.inference.service import Input, InspectService
from omokage.core.inference.sidecar import Policy, Sidecar


def inspect(
    ctx: typer.Context,
    images: list[Path] = typer.Argument(None, exists=True),
    model: str = "wd-vit-v3",
    model_path: Path | None = typer.Option(
        None,
        exists=True,
        file_okay=False,
        resolve_path=True,
        help=tr("Load this local model directory using the selected profile."),
    ),
    device: Device = "auto",
    dtype: Dtype = "auto",
    batch_size: int = 1,
    params: str = "{}",
    prompt: str = DEFAULT_PROMPT,
    language: str = "en",
    seed: int | None = None,
    backend: Backend = "auto",
    weight_budget_mb: int | None = None,
    attention: Attention | None = None,
    timeout: float | None = None,
    oom_retry: bool | None = typer.Option(None, "--oom-retry/--no-oom-retry"),
    oom_fallback: bool = True,
    preset: str | None = None,
    compile_model: bool = typer.Option(False, "--compile"),
    cuda_graphs: bool = False,
    static_cache: bool = False,
    attention_sites: str = "{}",
    attention_self_test: bool = False,
    attention_strict: bool = False,
    raw: bool = False,
    postprocess: str = "{}",
    as_json: bool = typer.Option(False, "--json"),
    jsonl: bool = False,
    write: bool = False,
    output_dir: Path | None = None,
    policy: Policy = "skip",
    review: bool = False,
    plan: bool = False,
    extension: str | None = None,
) -> None:
    """Inspect one or more images or directories, in input order."""
    if as_json and jsonl:
        raise typer.BadParameter(tr("Choose one output format"))
    if review and not (write or output_dir):
        raise typer.BadParameter(tr("--review requires --write or --output-dir"))
    extension = extension or (".caption" if model in ("git-large-textcaps", "sd-blip-large") else ".txt")
    if not extension.startswith(".") or Path(extension).name != extension or extension in (".", ".."):
        raise typer.BadParameter(tr("Expected a sidecar extension such as .txt"))
    inputs = []
    targets = set()

    def confirm(path: Path, text: str) -> bool:
        typer.echo(f"{path}\n{text}", err=True)
        return typer.confirm(tr("Save caption?"), err=True)

    service = InspectService()
    try:
        arguments = dict(
            model=model,
            device=device,
            dtype=dtype,
            attention=attention,
            oom_retry=oom_retry,
            timeout=timeout,
            attention_sites=json.loads(attention_sites),
            attention_self_test=attention_self_test,
            oom_fallback=oom_fallback,
            batch_size=batch_size,
            params=json.loads(params),
            backend=backend,
            weight_budget_mb=weight_budget_mb,
            prompt=prompt,
            language=language,
            seed=seed,
            preset=preset,
            compile=compile_model,
            cuda_graphs=cuda_graphs,
            static_cache=static_cache,
            attention_strict=attention_strict,
            raw=raw,
            postprocess=json.loads(postprocess),
        )
        options = Options.model_validate(
            {k: v for k, v in arguments.items() if getattr(ctx.get_parameter_source("compile_model" if k == "compile" else k), "name", "") != "DEFAULT"}
        )
        options._local_path = model_path
        if plan:
            typer.echo(json.dumps(service.preview(options), ensure_ascii=False, indent=2))
            return
        for path in images or []:
            if path.is_dir():
                paths = sorted(p for p in path.rglob("*") if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"} and p.is_file())
            else:
                paths = [path]
            for image in paths:
                sidecar = None
                if write or output_dir:
                    relative = image.relative_to(path) if path.is_dir() else Path(image.name)
                    dest = ((output_dir / relative) if output_dir else image).with_suffix(extension)
                    resolved = dest.resolve()
                    if resolved == image.resolve() or resolved in targets or dest.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}:
                        raise typer.BadParameter(tr("Conflicting output path: {path}", path=dest))
                    targets.add(resolved)
                    sidecar = Sidecar.select(dest, policy, confirm if review else None)
                inputs.append(Input(image.name, image, sidecar))
        run = service.create(options, inputs)
    except DomainError:
        raise
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    events = service.events(run)
    try:
        for event in events:
            if jsonl:
                typer.echo(json.dumps(event, ensure_ascii=False))
            elif event["type"] == "item.result" and not as_json:
                typer.echo(event["text"])
            if event["type"] in ("run.error", "item.error", "run.fallback"):
                typer.echo(event["message"], err=True)
        if as_json:
            typer.echo(json.dumps(service.get(run.id), ensure_ascii=False))
        if event["status"] != "completed":
            raise typer.Exit(exit_status(408) if event.get("code") == "timeout" else 1)
    finally:
        run.stop.set()
        events.close()
