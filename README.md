# Notte browser capture

Run a Python worker in a disposable Smol cloud machine. It opens a Notte browser,
visits one URL, saves a screenshot of the current viewport, and extracts Markdown
from the same session. No LLM key or browser login is needed.

## Run

Install [uv](https://docs.astral.sh/uv/) and run these commands from the project root.

```sh
uv sync --locked
cp -n .env.example .env
```

Fill in the keys in the gitignored `.env` or export them in your shell. Exported
variables take precedence.

| Variable | Purpose |
| --- | --- |
| `NOTTE_API_KEY` | Required for all captures. Passed directly to Notte. |
| `SMOL_CLOUD_TOKEN` | Required for cloud mode. Needs permission to create, execute on, transfer files to and from, and delete machines. |
| `TRACEROOT_API_KEY` | Optional project key. Enables tracing inside the worker. |
| `TRACEROOT_HOST_URL` | Optional TraceRoot server. Defaults to https://app.traceroot.ai. |

Run the cloud demo with a public URL.

```sh
uv run --locked main.py https://www.yahoo.com/
```

To run the Python worker on your computer with only a Notte key, use
`--local`. Both modes start a live Notte cloud browser and can incur charges.
Cloud mode also uses Smol compute.

```sh
uv run --locked main.py --local --output outputs https://www.yahoo.com/
```

## Results

Markdown goes to stdout. Progress and the local result path go to stderr.
Each successful run creates a unique folder under `outputs/` or the specified
output directory.

- `screenshot.jpg` contains the browser viewport at capture time.
- `content.md` contains the rendered page converted to Markdown, including navigation.
- `metadata.json` records requested and observed URLs, title, snapshot time,
  Notte session ID, TraceRoot trace ID when available, and browser run duration.

The worker captures the page after navigation. Dynamic content can change
between the screenshot and extraction. Use trusted URLs and treat downloaded
content as untrusted data. The files can contain sensitive page content.

## Execution and tracing

The launcher uploads only `agent.py`, `pyproject.toml` and `uv.lock`. The guest
installs worker dependencies before receiving the URL and worker credentials
through standard input. The Smol token stays on the host. The Notte endpoint is
fixed to https://api.notte.cc.

When tracing is enabled, look for `browser_agent` in TraceRoot. Its child spans
cover browser startup, navigation, screenshot, extraction and shutdown.
Argument and result capture are disabled. Exceptions may still contain URLs
or other diagnostic details.

The worker closes the browser after capture or a failed page operation. The
launcher checks the JPEG, Markdown and metadata before publishing the local
directory. It requests machine deletion even on failure. A five-minute browser
limit and a fifteen-minute machine TTL bound interrupted runs.

## Offline tests

```sh
uv run --locked python -m pytest -q
```

Tests use mocked service calls and a generated JPEG. They require no credentials.
