"""Capture a rendered webpage in a Smol cloud machine or from this computer."""
import argparse
import json
import os
import sys
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4

from dotenv import load_dotenv
from PIL import Image
from rich.console import Console

ROOT = Path(__file__).resolve().parent
FILES = ("screenshot.jpg", "content.md", "metadata.json")
log = Console(stderr=True, markup=False, highlight=False)


def validate(directory):
    with Image.open(directory / "screenshot.jpg", formats=["JPEG"]) as image:
        image.load()
    if not (directory / "content.md").read_text(encoding="utf-8").strip():
        raise ValueError("The page returned no Markdown content")
    metadata = json.loads((directory / "metadata.json").read_bytes())
    if not metadata.get("session_id") or not metadata.get("url"):
        raise ValueError("Incomplete browser metadata")


def cloud_capture(url, directory):
    from smol import ConnectOptions, ExecOptions, Machine, MachineConfig

    config = MachineConfig(
        image="ghcr.io/astral-sh/uv:python3.12-bookworm-slim",
        command=["sleep", "900"], network=True, ttl_seconds=900,
    )
    log.print("Starting Smol cloud machine")
    with Machine.create(config, ConnectOptions(target="cloud")) as machine:
        log.print(f"Preparing worker on {machine.id}")
        for name in ("agent.py", "pyproject.toml", "uv.lock"):
            machine.write_file("/tmp/" + name, (ROOT / name).read_bytes())
        setup = machine.exec(
            ["uv", "sync", "--locked", "--no-default-groups"],
            ExecOptions(workdir="/tmp", timeout=300),
        )
        if setup.exit_code:
            raise RuntimeError(f"Worker setup failed. {setup.stderr[-800:]}")

        keys = ("NOTTE_API_URL", "NOTTE_REQUEST_ORIGIN", "NOTTE_API_KEY", "TRACEROOT_API_KEY", "TRACEROOT_HOST_URL")
        env = {key: os.environ[key] for key in keys if os.getenv(key)}
        log.print("Running Notte capture")
        result = machine.exec(
            ["/tmp/.venv/bin/python", "/tmp/agent.py"],
            ExecOptions(workdir="/tmp", timeout=360, stdin=json.dumps({"url": url, "env": env})),
        )
        if result.exit_code:
            raise RuntimeError(f"Browser worker failed. {result.stderr[-800:]}")
        log.print("Downloading and checking files")
        for name in FILES:
            (directory / name).write_bytes(machine.read_file("/tmp/" + name))
        validate(directory)


def execute(url, output, local):
    output.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_") + uuid4().hex[:8]
    destination = output / run_id
    with TemporaryDirectory(dir=output) as tmp:
        directory = Path(tmp)
        if local:
            with redirect_stdout(sys.stderr):
                from agent import run

                log.print("Running Notte capture from local Python")
                run(url, directory)
            validate(directory)
        else:
            cloud_capture(url, directory)
        directory.rename(destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="HTTP or HTTPS page to capture")
    parser.add_argument("--output", type=Path, default=Path("outputs"), help="Parent directory for runs")
    parser.add_argument("--local", action="store_true", help="Skip Smol Cloud. Still uses a live Notte browser.")
    args = parser.parse_args()
    try:
        parsed = urlsplit(args.url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
            raise ValueError
        _ = parsed.port
    except ValueError:
        parser.error("Provide an HTTP(S) URL without embedded credentials")
    load_dotenv(ROOT / ".env")
    required = ["NOTTE_API_KEY"] if args.local else ["NOTTE_API_KEY", "SMOL_CLOUD_TOKEN"]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        parser.error("Missing " + ", ".join(missing) + ". Set environment variables or use .env")
    os.environ.update(NOTTE_API_URL="https://api.notte.cc", NOTTE_REQUEST_ORIGIN="cli")
    if not os.getenv("TRACEROOT_API_KEY"):
        log.print("TraceRoot disabled (no API key)")
    try:
        directory = execute(args.url, args.output, args.local)
        log.print(f"Saved files in {directory.resolve()}")
        sys.stdout.write((directory / "content.md").read_text(encoding="utf-8"))
    except Exception as exc:
        message = str(exc)
        for name in ("NOTTE_API_KEY", "TRACEROOT_API_KEY", "SMOL_CLOUD_TOKEN"):
            if os.getenv(name):
                message = message.replace(os.environ[name], "[redacted]")
        log.print(f"{type(exc).__name__} — {message}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
