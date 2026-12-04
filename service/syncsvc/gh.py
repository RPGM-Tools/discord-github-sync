"""A thin wrapper around the GitHub command-line tool, replaceable in tests."""

import json
import subprocess

_runner = None


def set_runner(fn):
    """Install a replacement for tests: fn(args, input_text) -> str."""
    global _runner
    _runner = fn


def run(*args, input_text=None, timeout=120):
    if _runner is not None:
        return _runner(list(args), input_text)
    proc = subprocess.run(
        ["gh", *args], input=input_text, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])} failed: {proc.stderr.strip()[:300]}")
    return proc.stdout


def run_json(*args, default=None, **kwargs):
    out = run(*args, **kwargs)
    if not out.strip():
        return default
    return json.loads(out)


def api_since(endpoint, since, pages=5):
    """Fetch comment-like items updated since a timestamp, oldest first, up to `pages` pages."""
    found = []
    for page in range(1, pages + 1):
        batch = run_json(
            "api", f"{endpoint}?since={since}&sort=updated&direction=asc&per_page=100&page={page}", default=[],
        )
        found.extend(batch)
        if len(batch) < 100:
            break
    return found
