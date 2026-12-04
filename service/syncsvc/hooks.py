"""Optional command hooks. A hook is any program: it reads one JSON object on stdin and writes one JSON object on stdout.

Hooks are how you plug in a language model, a classifier, or your own rules. The service never needs one to work."""

import json
import shlex
import subprocess


class HookError(RuntimeError):
    pass


def call(config, name, payload, timeout=60):
    """Run the hook called `name`, or return None when it is not configured."""
    spec = config.get("hooks", {}).get(name)
    if not spec:
        return None
    command = spec["command"] if isinstance(spec, dict) else spec
    argv = command if isinstance(command, list) else shlex.split(command)
    try:
        proc = subprocess.run(
            argv, input=json.dumps(payload, ensure_ascii=False), capture_output=True, text=True,
            encoding="utf-8", timeout=spec.get("timeout", timeout) if isinstance(spec, dict) else timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HookError(f"hook '{name}' did not run: {exc}") from exc
    if proc.returncode != 0:
        raise HookError(f"hook '{name}' exited {proc.returncode}: {proc.stderr.strip()[:200]}")
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise HookError(f"hook '{name}' did not print JSON") from exc
    if not isinstance(result, dict):
        raise HookError(f"hook '{name}' must print a JSON object")
    return result


def required(config, name):
    spec = config.get("hooks", {}).get(name)
    return bool(isinstance(spec, dict) and spec.get("required"))
