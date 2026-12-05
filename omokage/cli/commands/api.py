import json
from contextlib import ExitStack
from pathlib import Path

import httpx
import typer

from omokage.api.access import client_headers
from omokage.core.i18n import current_locale
from omokage.core.net.discovery import server_url


def api(
    path: str,
    method: str = "GET",
    data: str | None = None,
    image: list[Path] = typer.Option([], "--image", exists=True, dir_okay=False),
    output: Path | None = None,
    server: str = "",
) -> None:
    """Call the management API. Use --output for a dataset archive."""
    with ExitStack() as stack:
        files = [(("image" if path.rstrip("/").endswith("/samples") else "images"), (p.name, stack.enter_context(p.open("rb")))) for p in image]
        try:
            body = json.loads(data) if data else None
            with httpx.stream(
                method.upper(),
                f"{(server or server_url()).rstrip('/')}/api/v1/{path.lstrip('/')}",
                json=body if not files else None,
                files=files or None,
                data={"options": data} if files and data else None,
                headers=client_headers() | {"Accept-Language": current_locale.get(), "X-Omokage-Client": "cli"},
                timeout=None,
            ) as response:
                if not response.is_success:
                    from omokage.core.errors import exit_status

                    response.read()
                    try:
                        detail = response.json()
                        typer.echo(f"{detail['code']}: {detail['message']}", err=True)
                    except (KeyError, ValueError):
                        typer.echo(response.text, err=True)
                    raise typer.Exit(exit_status(response.status_code))
                if output:
                    with output.open("wb") as out:
                        for chunk in response.iter_bytes():
                            out.write(chunk)
                else:
                    for line in response.iter_lines():
                        typer.echo(line)
        except (httpx.HTTPError, ValueError) as exc:
            raise typer.BadParameter(str(exc)) from exc
