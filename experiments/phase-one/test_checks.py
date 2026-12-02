"""Tests for the Phase 1 smoke's app-scope and fixture boundaries."""

import json
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from checks import APP, CURRENT, NEXT, configure, upgrade, verify_service


class FixtureTests(TestCase):
    def test_upgrade_only_changes_the_synthetic_catalog_revision(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            configure(root, "arm64", "cluster", "node", "network", "hf-test")
            old = json.loads((root / "config.json").read_text())
            token = (root / "core-token").read_bytes()

            self.assertEqual(stat.S_IMODE((root / "core-token").stat().st_mode), 0o600)
            self.assertGreaterEqual(len(token.strip()), 32)
            self.assertNotIn(token.strip(), (root / "config.json").read_bytes())
            self.assertIn(
                "version: 1.10.4", (root / "repo/whoami/config.yaml").read_text()
            )

            upgrade(root)
            new = json.loads((root / "config.json").read_text())
            self.assertEqual(set(old["admissions"][APP]), {CURRENT, NEXT})
            self.assertEqual(new["admissions"], old["admissions"])
            self.assertNotEqual(
                new["repositories"][0]["revision"], old["repositories"][0]["revision"]
            )
            self.assertEqual((root / "core-token").read_bytes(), token)
            self.assertIn(
                "version: 1.11.0", (root / "repo/whoami/config.yaml").read_text()
            )


class ServiceChecks(TestCase):
    def fixture(self, ports=None, mounts=None):
        return {
            "Spec": {
                "Mode": {"Replicated": {"Replicas": 0}},
                "EndpointSpec": {"Ports": ports},
                "TaskTemplate": {
                    "ContainerSpec": {
                        "Image": (
                            "docker.io/traefik/whoami@sha256:"
                            "1699d99cb4b9acc17f74ca670b3d8d0b7ba27c948b3445f0593b58ebece92f04"
                        ),
                        "Mounts": mounts,
                    },
                    "Networks": [{"Target": "lab-overlay"}],
                },
            }
        }

    def test_accepts_only_expected_image_network_and_replica_count(self):
        verify_service(self.fixture(), "lab-overlay", CURRENT, 0)
        for network, version, replicas in (
            ("foreign", CURRENT, 0),
            ("lab-overlay", NEXT, 0),
            ("lab-overlay", CURRENT, 1),
        ):
            with self.assertRaises(ValueError):
                verify_service(self.fixture(), network, version, replicas)

    def test_rejects_published_ports_and_mounts_in_default_app_profile(self):
        for source in (
            self.fixture(ports=[{"TargetPort": 80, "PublishedPort": 80}]),
            self.fixture(mounts=[{"Source": "/run/docker.sock", "Target": "/data"}]),
        ):
            with self.assertRaises(ValueError):
                verify_service(source, "lab-overlay", CURRENT, 0)
