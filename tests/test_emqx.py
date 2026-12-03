"""Admission and public configuration behavior for the pinned EMQX app."""

import tempfile
import unittest
from pathlib import Path

from hassfleet.catalog import Catalog, Repository
from hassfleet.emqx import normalize_options, option_environment, permits_release

_INDEX = "ghcr.io/hassio-addons/emqx@sha256:de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d"
# Generated store configuration from hassio-addons/repository@8f6edd7.
_MANIFEST = b"""name: EMQX
version: 0.10.1
slug: emqx
description: The most scalable MQTT broker for IoT. An alternative for the Mosquitto
  app
url: https://github.com/hassio-addons/app-emqx
startup: services
ingress: true
ingress_port: 18083
ingress_stream: true
init: false
panel_icon: mdi:pipe
panel_title: EMQX
arch:
- aarch64
- amd64
map:
- ssl
- addon_config:rw
options:
  env_vars: []
host_network: true
schema:
  env_vars:
  - name: match(^EMQX_([A-Z0-9_])+$)
    value: str
image: ghcr.io/hassio-addons/emqx
"""


class EmqxProfileTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manifest = root / "config.yaml"
        self.manifest.write_bytes(_MANIFEST)
        self.repo = Repository(
            "a0d7b954",
            "https://github.com/hassio-addons/repository",
            "8f6edd7051eeec606c0ae1f909a5bf3ccf1af9d1",
            root,
        )

    def test_exact_manifest_and_oci_index_match_the_profile(self):
        (release,) = Catalog([self.repo]).releases()

        self.assertEqual(
            release.manifest_sha256,
            "67bc43e2519cc7b04acc1bb3a22b013ec2561f38c8f7474076f211117bb5b9be",
        )
        self.assertTrue(permits_release(release, _INDEX, "amd64"))
        self.assertTrue(permits_release(release, _INDEX, "aarch64"))

    def test_manifest_drift_is_denied_even_when_capability_names_dont_change(self):
        (original,) = Catalog([self.repo]).releases()
        self.manifest.write_bytes(
            _MANIFEST.replace(b"ingress_port: 18083", b"ingress_port: 18084")
        )
        (changed,) = Catalog([self.repo]).releases()

        self.assertEqual(original.unsupported, changed.unsupported)
        self.assertFalse(permits_release(changed, _INDEX, "amd64"))

    def test_accepts_only_index_or_matching_platform_child(self):
        (release,) = Catalog([self.repo]).releases()
        amd64 = "ghcr.io/hassio-addons/emqx@sha256:605401c62ea02e7b26c1e65407d952266fdab18c145e2cb7f8fcadc36d088809"

        self.assertTrue(permits_release(release, amd64, "amd64"))
        self.assertFalse(permits_release(release, amd64, "aarch64"))
        self.assertFalse(permits_release(release, _INDEX, "armv7"))
        self.assertFalse(
            permits_release(release, "ghcr.io/hassio-addons/emqx:0.10.1", "amd64")
        )
        self.assertFalse(
            permits_release(
                release, _INDEX.replace("hassio-addons", "example"), "amd64"
            )
        )
        self.assertFalse(permits_release(release, None, "amd64"))

    def test_other_repository_slug_cannot_claim_the_pinned_profile(self):
        other = Repository(
            "alternate", self.repo.url, self.repo.revision, self.repo.root
        )
        (release,) = Catalog([other]).releases()

        self.assertFalse(permits_release(release, _INDEX, "amd64"))

    def test_admitted_console_level_passes_through_without_sharing_input(self):
        option = {"name": "EMQX_LOG__CONSOLE__LEVEL", "value": "notice"}
        normalized = normalize_options({"env_vars": [option]})

        self.assertEqual(normalized, {"env_vars": [option]})
        self.assertEqual(
            option_environment(normalized), ("EMQX_LOG__CONSOLE__LEVEL=notice",)
        )

        option["value"] = "warning"
        self.assertEqual(normalized["env_vars"][0]["value"], "notice")

    def test_unset_options_delivery_has_no_environment_assignments(self):
        self.assertEqual(normalize_options({}), {"env_vars": []})
        self.assertEqual(option_environment({"env_vars": []}), ())

    def test_rejects_values_that_would_be_printed_unsafely_by_startup(self):
        option_name = "EMQX_LOG__CONSOLE__LEVEL"
        cases = (
            None,
            {"password": "sensitive-value"},
            {"env_vars": {"name": option_name, "value": "warning"}},
            {"env_vars": [{"name": "EMQX_NODE__COOKIE", "value": "sensitive-value"}]},
            {"env_vars": [{"name": option_name, "value": "sensitive-value"}]},
            {"env_vars": [{"name": option_name, "value": "warning\0"}]},
            {"env_vars": [{"name": option_name, "value": "warning\n"}]},
            {"env_vars": [{"name": option_name, "value": "debug"}]},
            {"env_vars": [{"name": option_name, "value": "x" * 65536}]},
            {"env_vars": [{"name": option_name, "value": {"level": "warning"}}]},
            {"env_vars": [{"name": option_name, "value": 1}]},
            {
                "env_vars": [
                    {
                        "name": option_name,
                        "value": "warning",
                        "extra": "sensitive-value",
                    }
                ]
            },
            {"env_vars": [{"name": option_name, "value": "warning"}] * 2},
        )

        for number, options in enumerate(cases):
            with self.subTest(case=number), self.assertRaises(ValueError) as context:
                normalize_options(options)
            self.assertNotIn("sensitive-value", str(context.exception))


if __name__ == "__main__":
    unittest.main()
