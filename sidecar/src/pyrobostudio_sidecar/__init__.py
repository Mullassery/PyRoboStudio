def main(argv: list[str] | None = None) -> None:
    """Console entry point: run the sidecar server (default 127.0.0.1:8787)."""
    import argparse
    import os
    from importlib.metadata import PackageNotFoundError, version

    from pyrobostudio_sidecar import workspace

    try:
        pkg_version = version("pyrobostudio-sidecar")
    except PackageNotFoundError:
        pkg_version = "unknown"
    parser = argparse.ArgumentParser(
        prog="pyrobostudio-sidecar",
        description="Serve PyRoboStudio's read-only API from your files, or from the packaged sample data.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="port to listen on (default: 8787)")
    parser.add_argument(
        "--ws-port",
        type=int,
        default=9887,
        help="port of the Foxglove WebSocket that replays the recording, 0 for none (default: 9887)",
    )
    workspace.add_arguments(parser)
    parser.add_argument(
        "--fixtures",
        help="directory of recorded sample data to serve instead of the packaged one "
        "(same as setting PYROBOSTUDIO_FIXTURES)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {pkg_version}")
    args = parser.parse_args(argv)
    if args.fixtures:
        os.environ["PYROBOSTUDIO_FIXTURES"] = args.fixtures

    import uvicorn

    from pyrobostudio_sidecar.server import create_app

    try:
        app = create_app(ws_port=args.ws_port or None, workspace=workspace.from_arguments(args))
    except ValueError as e:
        parser.error(str(e))
    uvicorn.run(app, host=args.host, port=args.port)
