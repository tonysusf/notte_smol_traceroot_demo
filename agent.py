"""One browser run. This file also runs standalone in the cloud guest."""
import json
import os
import sys
from pathlib import Path
from time import monotonic

import traceroot
from notte_sdk import NotteClient


def traced(name, kind, function):
    if not os.getenv("TRACEROOT_API_KEY"):
        return function
    return traceroot.observe(
        name=name, type=kind, capture_input=False, capture_output=False
    )(function)


def capture(url: str, directory: Path):
    started = monotonic()
    client = NotteClient(api_key=os.environ["NOTTE_API_KEY"], server_url="https://api.notte.cc")
    session = client.Session(open_viewer=False, max_duration_minutes=5)
    traced("start_browser", "tool", session.start)()
    try:
        traced("navigate", "tool", session.execute)(type="goto", url=url)
        page = traced("capture_screenshot", "tool", session.observe)()
        (directory / "screenshot.jpg").write_bytes(page.screenshot.bytes())
        markdown = traced("extract_content", "tool", session.scrape)(only_main_content=False)
        (directory / "content.md").write_text(markdown, encoding="utf-8")
        metadata = {
            "requested_url": url,
            "url": page.metadata.url,
            "title": page.metadata.title,
            "timestamp": page.metadata.timestamp.isoformat(),
            "session_id": session.session_id,
            "trace_id": traceroot.get_current_trace_id(),
        }
    finally:
        traced("close_browser", "tool", session.stop)()
    metadata["duration_seconds"] = round(monotonic() - started, 3)
    (directory / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def run(url: str, directory: Path):
    if os.getenv("TRACEROOT_API_KEY"):
        traceroot.initialize()
    try:
        traced("browser_agent", "agent", capture)(url, directory)
    finally:
        if os.getenv("TRACEROOT_API_KEY"):
            traceroot.shutdown()


if __name__ == "__main__":
    request = json.load(sys.stdin)
    os.environ.update(request["env"])
    run(request["url"], Path.cwd())
