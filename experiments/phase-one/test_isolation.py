"""Exercise the smoke runner's Docker boundary with a recording fake daemon."""

import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

RUNNER = Path(__file__).with_name("run.sh")
DOCKER = """#!/usr/bin/env python3
import json
import os
import pathlib
import sys

argv = sys.argv[1:]
with open(os.environ["DOCKER_TEST_TRACE"], "a") as trace:
    trace.write(json.dumps(argv) + "\\n")
cmd = argv[2:]
mode = os.environ["DOCKER_TEST_MODE"]
if cmd[:2] == ["context", "inspect"]:
    if mode == "remote":
        print("tcp://192.0.2.8:2376")
    else:
        print("unix://" + os.environ["HOME"] + "/.docker/run/docker.sock")
elif cmd[:1] == ["info"]:
    print("Docker Desktop|active|fixture-engine" if mode == "swarm" else
          "Docker Desktop|inactive|fixture-engine")
elif cmd[:2] in (["volume", "create"], ["network", "create"]):
    name = cmd[-1]
    label = cmd[cmd.index("--label")+1].split("=",1)[1]
    pathlib.Path(os.environ["DOCKER_TEST_STATE"], name).write_text(label)
    print(name)
elif cmd[:1] == ["run"]:
    # Model a failed create that leaves a foreign-named container behind.
    sys.exit(42)
elif cmd[:1] == ["inspect"]:
    kind = cmd[cmd.index("--type")+1]
    name = cmd[-1]
    if kind == "network":
        print(pathlib.Path(os.environ["DOCKER_TEST_STATE"], name).read_text())
    else:
        print("a-different-lab-owner")
elif cmd[:2] == ["network", "rm"]:
    print(cmd[-1])
else:
    sys.exit(87)
"""


class IsolationBoundaryTests(TestCase):
    def run_smoke(
        self, mode, context="desktop-linux", option="--bootstrap-only", browser="0"
    ):
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            fake = work / "docker"
            fake.write_text(DOCKER)
            fake.chmod(0o700)
            trace = work / "trace"
            result = subprocess.run(
                ["bash", str(RUNNER), context, option],
                check=False,
                capture_output=True,
                text=True,
                env={
                    **os.environ,
                    "PATH": f"{work}:{os.environ['PATH']}",
                    "DOCKER_TEST_TRACE": str(trace),
                    "DOCKER_TEST_STATE": str(work),
                    "DOCKER_TEST_MODE": mode,
                    "HASSFLEET_LAB_BROWSER": browser,
                },
                timeout=12,
            )
            calls = (
                [json.loads(line)[2:] for line in trace.read_text().splitlines()]
                if trace.exists()
                else []
            )
        return result, calls

    def test_rejects_unapproved_context_before_any_docker_command(self):
        result, calls = self.run_smoke("remote", context="default")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(calls, [])

    def test_rejects_remote_endpoint_for_desktop_named_context(self):
        result, calls = self.run_smoke("remote")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([call[0:2] for call in calls], [["context", "inspect"]])

    def test_browser_mode_rejects_a_remote_desktop_endpoint(self):
        result, calls = self.run_smoke("remote", option="--browser")
        self.assertEqual(result.returncode, 1)
        self.assertEqual([call[:2] for call in calls], [["context", "inspect"]])

    def test_emqx_mode_rejects_an_active_outer_swarm_before_creating_anything(self):
        result, calls = self.run_smoke("swarm", option="--emqx")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            [call[:2] for call in calls], [["context", "inspect"], ["info", "--format"]]
        )

    def test_emqx_ingress_mode_rejects_an_active_outer_swarm_before_creating_anything(
        self,
    ):
        result, calls = self.run_smoke("swarm", option="--emqx-ingress")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            [call[:2] for call in calls], [["context", "inspect"], ["info", "--format"]]
        )

    def test_rejects_an_active_outer_swarm_without_mutation(self):
        result, calls = self.run_smoke("swarm")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([call[0] for call in calls], ["context", "info"])

    def test_optional_emqx_browser_rejects_other_modes_before_using_docker(self):
        result, calls = self.run_smoke("swarm", option="--emqx", browser="1")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(calls, [])

    def test_optional_emqx_browser_rejects_a_remote_engine(self):
        result, calls = self.run_smoke("remote", option="--emqx-ingress", browser="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual([call[:2] for call in calls], [["context", "inspect"]])

    def test_failed_setup_only_removes_a_resource_with_its_run_label(self):
        result, calls = self.run_smoke("cleanup")
        self.assertEqual(result.returncode, 42, result.stderr)
        removal_calls = [call for call in calls if "rm" in call[:2]]
        self.assertEqual(len(removal_calls), 1)
        self.assertEqual(removal_calls[0][:2], ["network", "rm"])
        self.assertIn("owner label", result.stderr)
        self.assertFalse(any("swarm" in call for call in calls))
