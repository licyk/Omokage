import typer


def webui(host: str = "127.0.0.1", port: int = 7870, strict_port: bool = False, prefix: str = "", ssl_certfile: str | None = None, ssl_keyfile: str | None = None) -> None:
    serve(host, port, strict_port, prefix, False, ssl_certfile, ssl_keyfile)


def agent(host: str = "127.0.0.1", port: int = 7871, prefix: str = "", ssl_certfile: str | None = None, ssl_keyfile: str | None = None) -> None:
    serve(host, port, True, prefix, True, ssl_certfile, ssl_keyfile)


def serve(host: str, port: int, strict_port: bool, prefix: str, agent_only: bool, ssl_certfile: str | None = None, ssl_keyfile: str | None = None) -> None:
    import uvicorn

    from omokage.api.app import create_app
    from omokage.core.net.discovery import advertise
    from omokage.core.net.ports import bind_first_free_port, is_loopback

    with bind_first_free_port(host, port, strict_port) as sock:
        address = f"[{host}]" if ":" in host else host
        hosts = {host, "localhost", "127.0.0.1", "::1"} if is_loopback(host) else set()
        api_app = create_app(
            prefix=prefix, hosts=hosts, agent_only=agent_only, overrides={k: v for k, v in {"ssl_certfile": ssl_certfile, "ssl_keyfile": ssl_keyfile}.items() if v}
        )
        settings = api_app.state.service.config.value
        scheme = "https" if settings.ssl_certfile else "http"
        url = f"{scheme}://{address}:{sock.getsockname()[1]}/" + prefix.strip("/")
        typer.echo(f"Omokage: {url}", err=True)
        with advertise(None, url.rstrip("/")):
            uvicorn.Server(uvicorn.Config(api_app, ssl_certfile=settings.ssl_certfile, ssl_keyfile=settings.ssl_keyfile)).run(sockets=[sock])
