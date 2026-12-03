"""App-scoped TCP startup responses for the bounded EMQX fixture."""

import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

OPTIONS = json.loads(
    Path(os.environ.get("LAB_OPTIONS_FILE", "/options.json")).read_text()
)
app_token = (
    os.environ.get("LAB_APP_TOKEN") or Path("/run/emqx-token").read_text().strip()
)
if not app_token:
    raise SystemExit("Missing disposable app credential")
APP_BEARER = f"Bearer {app_token}".encode()
APP = {"slug": "a0d7b954_emqx", "name": "EMQX", "version": "0.10.1"}
HOST = {"hostname": "emqx-lab", "timezone": "Etc/UTC"}
ROUTES = {
    "/addons/self/options/config": {**OPTIONS, "log_level": "info"},
    "/addons/self/info": APP,
    "/info": HOST,
}


class AppAPI(BaseHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass

    def do_GET(self):
        supplied = self.headers.get("Authorization", "").encode()
        if not supplied:
            self.reply(401, {"result": "error", "message": "Unauthorized"})
        elif not hmac.compare_digest(supplied, APP_BEARER) or self.path not in ROUTES:
            self.reply(403, {"result": "error", "message": "Forbidden"})
        else:
            self.reply(200, {"result": "ok", "data": ROUTES[self.path]})

    def reply(self, status, payload):
        content = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 8080), AppAPI) as server:
        server.serve_forever()
