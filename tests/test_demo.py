import json
import sys
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import smol
from notte_core.observation import Screenshot
from PIL import Image, UnidentifiedImageError

import agent
import main

URL = "https://example.com/"


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv("NOTTE_API_KEY", "dummy")
    monkeypatch.setenv("SMOL_CLOUD_TOKEN", "host-only")
    monkeypatch.delenv("TRACEROOT_API_KEY", raising=False)
    monkeypatch.setattr(main, "load_dotenv", lambda path: None)


@pytest.fixture
def jpeg():
    buf = BytesIO()
    Image.new("RGB", (20, 16), "blue").save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def browser(jpeg):
    with patch.object(agent, "NotteClient") as client:
        session = client.return_value.Session.return_value
        session.session_id = "test-session"
        session.observe.return_value = SimpleNamespace(
            screenshot=Screenshot(raw=jpeg),
            metadata=SimpleNamespace(title="Example", url=URL, timestamp=datetime.now(UTC)),
        )
        session.scrape.return_value = "# Example\n"
        yield session


def test_local_cli(tmp_path, monkeypatch, capsys, browser, jpeg):
    monkeypatch.setattr(sys, "argv", ["main.py", URL, "--local", "--output", str(tmp_path)])
    assert main.main() == 0
    assert capsys.readouterr().out == "# Example\n"
    directory, = tmp_path.iterdir()
    assert (directory / "screenshot.jpg").read_bytes() == jpeg
    assert json.loads((directory / "metadata.json").read_bytes())["url"] == URL
    browser.execute.assert_called_once_with(type="goto", url=URL)
    browser.stop.assert_called_once()


def test_trace_steps(browser, tmp_path, monkeypatch):
    monkeypatch.setenv("TRACEROOT_API_KEY", "dummy")
    with patch.object(agent, "traceroot") as trace:
        trace.observe.return_value = lambda fn: fn
        trace.get_current_trace_id.return_value = "abcd"
        directory = main.execute(URL, tmp_path, True)
        assert [c.kwargs["name"] for c in trace.observe.call_args_list] == [
            "browser_agent", "start_browser", "navigate", "capture_screenshot",
            "extract_content", "close_browser",
        ]
        assert json.loads((directory / "metadata.json").read_bytes())["trace_id"] == "abcd"
        trace.shutdown.assert_called_once()


def test_navigation_failure_closes_browser(browser, tmp_path):
    browser.execute.side_effect = RuntimeError("navigation failed")
    with pytest.raises(RuntimeError, match="navigation failed"):
        main.execute(URL, tmp_path, True)
    browser.stop.assert_called_once()
    assert not list(tmp_path.iterdir())


@pytest.fixture
def machine(jpeg):
    with patch.object(smol.Machine, "create") as create:
        guest = create.return_value
        guest.__enter__.return_value = guest
        guest.exec.return_value = SimpleNamespace(exit_code=0)
        guest.read_file.side_effect = {
            "/tmp/screenshot.jpg": jpeg,
            "/tmp/content.md": b"# Example",
            "/tmp/metadata.json": b'{"session_id":"test","url":"https://example.com/"}',
        }.__getitem__
        yield guest
        guest.__exit__.assert_called_once()


def test_cloud_download(machine, tmp_path, jpeg):
    directory = main.execute(URL, tmp_path, False)
    assert (directory / "screenshot.jpg").read_bytes() == jpeg
    assert (directory / "content.md").read_bytes() == b"# Example"
    command, options = machine.exec.call_args.args
    assert "dummy" not in str(command)
    assert "host-only" not in options.stdin
    assert json.loads(options.stdin)["env"]["NOTTE_API_KEY"] == "dummy"


def test_corrupt_download(machine, tmp_path):
    machine.read_file.side_effect = lambda path: b"corrupt"
    with pytest.raises(UnidentifiedImageError):
        main.execute(URL, tmp_path, False)
    assert not list(tmp_path.iterdir())


def test_failed_setup(machine, tmp_path):
    machine.exec.return_value = SimpleNamespace(exit_code=1, stderr="setup failure")
    with pytest.raises(RuntimeError, match="setup failure"):
        main.execute(URL, tmp_path, False)
    machine.read_file.assert_not_called()


@pytest.mark.parametrize("url", ["file:///etc/hosts", "example.org", "https://user:pass@example.org"])
def test_invalid_url(url, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", url])
    with pytest.raises(SystemExit) as error:
        main.main()
    assert error.value.code == 2
