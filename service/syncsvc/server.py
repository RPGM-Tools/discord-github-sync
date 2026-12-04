"""The loopback HTTP API the Discord bot (and your own tools) talk to."""

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import filing, scans

LOG = logging.getLogger("syncsvc.server")
MAX_BODY_BYTES = 512_000


def make_handler(config, state):
    post_routes = {
        "/v1/issues": lambda body: (200, filing.file_issue(config, state, body)),
        "/v1/issues/link": lambda body: (200, filing.link_issue(config, state, body)),
        "/v1/issues/context": lambda body: (202, filing.queue_context(config, state, body)),
        "/v1/issues/nudge": lambda body: (202, filing.queue_nudge(config, state, body)),
        "/v1/prs/link": lambda body: (200, scans.link_pr(config, state, body)),
        "/v1/updates/ack": lambda body: (200, {"acknowledged": filing.ack(state, _ids(body))}),
    }

    def _ids(body):
        ids = body.get("update_ids") if isinstance(body, dict) else None
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
            raise ValueError("update_ids must be an array of strings")
        return ids

    class Handler(BaseHTTPRequestHandler):
        server_version = "discord-github-sync/1.0"

        def log_message(self, fmt, *args):
            LOG.info("%s - %s", self.address_string(), fmt % args)

        def reply(self, status, data):
            encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self):  # noqa: N802
            route = post_routes.get(self.path)
            if route is None:
                self.reply(404, {"error": "not_found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "-1"))
                if length < 0 or length > MAX_BODY_BYTES:
                    raise ValueError("invalid or oversized Content-Length")
                status, result = route(json.loads(self.rfile.read(length)))
                self.reply(status, result)
            except (ValueError, json.JSONDecodeError) as exc:
                self.reply(400, {"error": "invalid_request", "detail": str(exc)})
            except Exception as exc:  # boundary: report the failure without leaking command output
                LOG.exception("request failed")
                self.reply(502, {"error": "request_failed", "detail": type(exc).__name__})

        def do_GET(self):  # noqa: N802
            if self.path == "/v1/health":
                self.reply(200, {"ok": True})
                return
            if self.path != "/v1/updates":
                self.reply(404, {"error": "not_found"})
                return
            try:
                filing.flush_context(config, state)
                self.reply(200, state.read()["updates"])
            except Exception:
                LOG.exception("update poll failed")
                self.reply(502, {"error": "update_poll_failed"})

    return Handler


def serve(config, state):
    server = ThreadingHTTPServer((config["host"], config["port"]), make_handler(config, state))
    LOG.info("listening on http://%s:%d/v1", config["host"], server.server_address[1])
    threading.Thread(target=scans.reconcile_loop, args=(config, state), name="reconcile", daemon=True).start()
    threading.Thread(target=scans.mirror_loop, args=(config, state), name="mirror", daemon=True).start()
    server.serve_forever()
