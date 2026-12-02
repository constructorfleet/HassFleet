"""Serve a fixed options response over separate lab Unix and TCP listeners."""

import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import UnixStreamServer


class Options(BaseHTTPRequestHandler):
    def do_GET(self):
        transport = self.server.transport
        if self.path != "/addons/self/options/config":
            self.send_error(404)
            return
        if transport == "tcp" and not hmac.compare_digest(
            self.headers.get("Authorization", ""), self.server.bearer
        ):
            self.send_error(403)
            return
        body = json.dumps({"result": "ok", "data": {"transport": transport}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        pass


if __name__ == "__main__":
    socket_path = "/fixture/supervisor.sock"
    with (
        UnixStreamServer(socket_path, Options) as local,
        ThreadingHTTPServer(("0.0.0.0", 8080), Options) as remote,
    ):
        local.transport = "unix"
        remote.transport = "tcp"
        remote.bearer = "Bearer " + os.environ["LAB_BEARER"]
        os.chmod(socket_path, 0o660)
        threading.Thread(target=local.serve_forever, daemon=True).start()
        remote.serve_forever()
