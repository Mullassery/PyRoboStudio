def main(argv: list[str] | None = None) -> None:
    """Console entry point: run the sidecar server (default 127.0.0.1:8787)."""
    import argparse
    import os
    from importlib.metadata import PackageNotFoundError, version

    try:
        pkg_version = version("pyrobostudio-sidecar")
    except PackageNotFoundError:
        pkg_version = "unknown"
    parser = argparse.ArgumentParser(
        prog="pyrobostudio-sidecar",
        description="Serve PyRoboStudio's read-only recorded-mode API from the packaged sample data.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="port to listen on (default: 8787)")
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

    uvicorn.run("pyrobostudio_sidecar.server:app", host=args.host, port=args.port)
