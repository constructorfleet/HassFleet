"""Disposable app-facing Supervisor responses for the Mosquitto experiment."""

import hmac
import json
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class AppAPI(BaseHTTPRequestHandler):
    def do_GET(self):
        self.respond_to_app()

    def do_POST(self):
        self.respond_to_app()

    def do_DELETE(self):
        self.respond_to_app()

    def respond_to_app(self):
        token = self.headers.get("Authorization", "").encode()
        identity = next(
            (
                role
                for credential, role in self.server.credentials
                if hmac.compare_digest(token, credential)
            ),
            None,
        )
        if identity is None:
            self.reply(401, {"result": "error", "message": "Unauthorized"})
            return

        route = (self.command, self.path)
        if route == ("GET", "/addons/self/options/config"):
            data = (
                json.loads(self.server.options.read_text())
                if identity == "mqtt"
                else {}
            )
        elif identity == "mqtt" and route == ("POST", "/discovery"):
            data = {"uuid": str(uuid.uuid4())}
        elif identity == "mqtt" and route in {
            ("POST", "/services/mqtt"),
            ("DELETE", "/services/mqtt"),
        }:
            data = {}
        else:
            self.reply(403, {"result": "error", "message": "Forbidden"})
            return
        self.reply(200, {"result": "ok", "data": data})

    def reply(self, status, payload):
        content = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    options_path, host, port = sys.argv[1:]
    tokens = [os.environ["LAB_APP_TOKEN"], os.environ["LAB_SIBLING_TOKEN"]]
    if not all(tokens) or tokens[0] == tokens[1]:
        raise SystemExit("Distinct lab app credentials required")
    with ThreadingHTTPServer((host, int(port)), AppAPI) as server:
        server.credentials = [
            (f"Bearer {token}".encode(), role)
            for token, role in zip(tokens, ("mqtt", "sibling"), strict=True)
        ]
        server.options = Path(options_path)
        print(server.server_port, flush=True)
        server.serve_forever()
