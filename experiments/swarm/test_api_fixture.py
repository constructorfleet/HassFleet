"""Black-box checks of the disposable app-facing Supervisor fixture."""

import http.client
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class AppIdentityTest(unittest.TestCase):
    def test_options_are_scoped_to_authenticated_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            options = Path(tmp, "options.json")
            options.write_text('{"logins": [], "fixture": "mosquitto-only"}')
            env = {
                **os.environ,
                "LAB_APP_TOKEN": "mqtt-test-token",
                "LAB_SIBLING_TOKEN": "sibling-test-token",
            }
            with subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).with_name("api_fixture.py")),
                    str(options),
                    "127.0.0.1",
                    "0",
                ],
                env=env,
                stdout=subprocess.PIPE,
                text=True,
            ) as api:
                try:
                    self.assertIsNotNone(api.stdout)
                    port = int(api.stdout.readline())
                    self.check(port, "/addons/self/options/config", None, 401)
                    self.check(port, "/addons/self/options/config", "unknown", 401)
                    self.check(
                        port,
                        "/addons/self/options/config",
                        "mqtt-test-token",
                        200,
                        {"logins": [], "fixture": "mosquitto-only"},
                    )
                    self.check(
                        port,
                        "/addons/self/options/config",
                        "sibling-test-token",
                        200,
                        {},
                    )
                    self.check(
                        port,
                        "/addons/core-mosquitto/options",
                        "sibling-test-token",
                        403,
                    )
                    self.check(port, "/supervisor/info", "mqtt-test-token", 403)
                finally:
                    api.terminate()
                    api.wait(timeout=5)

    def check(self, port, path, token, expected, data=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            conn.request("GET", path, headers=headers)
            response = conn.getresponse()
            self.assertEqual(response.status, expected)
            payload = json.loads(response.read())
            if data is not None:
                self.assertEqual(payload, {"result": "ok", "data": data})
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
