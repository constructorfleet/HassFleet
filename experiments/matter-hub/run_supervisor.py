"""Three scoped read-only Bashio routes for the unchanged native wrapper."""

import json
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONTROL = Path("/lab/control")


class Supervisor(BaseHTTPRequestHandler):
    def do_GET(self):
        expected = ("Bearer " + (CONTROL / "app-token").read_text().strip()).encode()
        provided = self.headers.get_all("Authorization", [])
        options = json.loads((CONTROL / "hub-options.json").read_text())
        responses = {
            "/addons/self/options/config": options,
            "/addons/self/info": {
                "name": "Home-Assistant-Matter-Hub",
                "slug": "local_hamh",
                "version": "2.1.0",
                "state": "started",
                "ingress_port": 18482,
            },
            "/info": {"timezone": "UTC", "hostname": "hassfleet-matter-manager"},
        }
        if len(provided) != 1 or not compare_digest(provided[0].encode(), expected):
            status, envelope = 401, {"result": "error", "message": "Bearer required"}
        elif self.path not in responses:
            status, envelope = 403, {"result": "error", "message": "Outside app scope"}
        else:
            status, envelope = 200, {"result": "ok", "data": responses[self.path]}
        payload = json.dumps(envelope).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, _format, *_args):
        pass


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 19124), Supervisor) as server:
        server.serve_forever()
