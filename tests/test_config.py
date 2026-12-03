"""Check the operator configuration and secret file interface."""

import json
import tempfile
import unittest
from pathlib import Path

from hassfleet.config import load_config


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.token = self.root / "token"
        self.token.write_text("a" * 48 + "\n")
        self.token.chmod(0o600)
        self.config = self.root / "controller.json"
        self.settings = {
            "state": "state.sqlite",
            "core_token_file": "token",
            "arch": "amd64",
            "listen": {"host": "127.0.0.1", "port": 8080},
            "repositories": [
                {
                    "id": "local",
                    "url": "https://example.invalid/apps",
                    "revision": "a" * 40,
                    "root": "apps",
                }
            ],
            "admissions": {},
            "swarm": {
                "socket_path": "/var/run/docker.sock",
                "cluster_id": "a" * 25,
                "node_id": "b" * 25,
                "namespace": "lab",
                "network_id": "c" * 25,
            },
        }

    def load(self):
        self.config.write_text(json.dumps(self.settings))
        return load_config(self.config)

    def test_resolves_paths_and_reads_one_private_token(self):
        config = self.load()
        self.assertEqual(config.state, self.root / "state.sqlite")
        self.assertEqual(config.repositories[0]["root"], self.root / "apps")
        self.assertEqual(config.token(), "a" * 48)

    def test_wildcard_listener_and_group_readable_token_rejected(self):
        self.settings["listen"]["host"] = "0.0.0.0"
        with self.assertRaisesRegex(ValueError, "private"):
            self.load()
        self.settings["listen"]["host"] = "127.0.0.1"
        self.token.chmod(0o640)
        with self.assertRaisesRegex(ValueError, "owner"):
            self.load().token()

    def test_emqx_lab_requires_explicit_boolean_opt_in(self):
        self.assertFalse(self.load().emqx_lab)
        self.settings["emqx_lab"] = True
        with self.assertRaisesRegex(ValueError, "emqx_token_file"):
            self.load()
        self.settings["emqx_token_file"] = "token"
        self.assertTrue(self.load().emqx_lab)
        with self.assertRaisesRegex(ValueError, "different tokens"):
            self.load().emqx_token()
        self.settings["emqx_lab"] = "true"
        with self.assertRaisesRegex(TypeError, "boolean"):
            self.load()

    def test_duplicate_config_keys_rejected(self):
        self.config.write_text('{"state":"a","state":"b"}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load_config(self.config)


if __name__ == "__main__":
    unittest.main()
