"""Serve the File editor startup options in an isolated Phase 0 lab."""

import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Options(BaseHTTPRequestHandler):
    def do_GET(self):
        token = self.headers.get("Authorization", "")
        if not hmac.compare_digest(token, "Bearer " + os.environ["LAB_TOKEN"]):
            status = 401
            response = {"result": "error", "message": "Unauthorized"}
        elif self.path != "/addons/self/options/config":
            status = 403
            response = {"result": "error", "message": "Forbidden"}
        else:
            status = 200
            response = {
                "result": "ok",
                "data": {
                    "dirsfirst": False,
                    "enforce_basepath": True,
                    "git": False,
                    "ignore_pattern": [".storage"],
                    "log_level": "info",
                    "ssh_keys": [],
                },
            }
        content = json.dumps(response).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, _format, *args):
        pass


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 80), Options) as server:
        server.serve_forever()
