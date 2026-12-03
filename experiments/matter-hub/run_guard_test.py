"""Check that invalid lab invocations stop before changing Docker state."""

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

RUNNER = Path(__file__).with_name("run.sh")


class RunGuardTests(TestCase):
    def invoke(self, *args):
        with TemporaryDirectory() as scratch:
            directory = Path(scratch)
            fake = directory / "docker"
            calls = directory / "calls"
            fake.write_text(
                "#!/bin/sh\n"
                'printf "%s\\n" "$*" >> "$MATTER_GUARD_CALLS"\n'
                'printf "%s\\n" "unix:///other/daemon.sock"\n'
            )
            fake.chmod(0o755)
            result = subprocess.run(
                ["bash", str(RUNNER), *args],
                env=os.environ
                | {
                    "PATH": str(directory) + os.pathsep + os.environ["PATH"],
                    "MATTER_GUARD_CALLS": str(calls),
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            return result.returncode, calls.read_text() if calls.exists() else ""

    def test_invalid_target_mode_and_run_id_never_contact_docker(self):
        for args in (
            ("default", "76c54fa1"),
            ("desktop-linux", "../escape"),
            ("desktop-linux", "76c54fa1", "--unknown"),
        ):
            with self.subTest(args=args):
                self.assertEqual(self.invoke(*args), (2, ""))

    def test_wrong_local_endpoint_stops_before_engine_requests(self):
        status, calls = self.invoke("desktop-linux", "76c54fa1")
        self.assertNotEqual(status, 0)
        self.assertEqual(len(calls.splitlines()), 1)
        self.assertTrue(calls.startswith("context inspect desktop-linux "))
