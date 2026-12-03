"""Drive the Swarm adapter with an Engine API double."""

import json
import struct
import unittest
from copy import deepcopy

from hassfleet.swarm import SwarmRuntime, SwarmRuntimeError

IMAGE = "example.test/approved@sha256:" + "a" * 64
NEXT_IMAGE = "example.test/approved@sha256:" + "b" * 64
CLUSTER = "cluster-1"
NODE = "node-1"
SERVICE = "service-1"
NETWORK = "network-1"
SLUG = "core_example"
EMQX_SLUG = "a0d7b954_emqx"
LAB_TOKEN = "e" * 64
EMQX_INDEX = (
    "ghcr.io/hassio-addons/emqx@sha256:"
    "de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d"
)
EMQX_PLATFORM = (
    "ghcr.io/hassio-addons/emqx@sha256:"
    "4e991dc64e70ae8480e0a569caaa1b94a856548a58423a065080d5186827a075"
)


class EngineDouble:
    def __init__(self):
        self.cluster = CLUSTER
        self.manager = True
        self.local_node = NODE
        self.volumes = {}
        self.owner_state = "ready"
        self.network_internal = True
        self.service = None
        self.tasks = []
        self.calls = []
        self.frames = b""
        self.conflicts = []
        self.override_service_read = None

    def __call__(self, method, path, *, body=None, query=None, limit=0):
        self.calls.append((method, path, deepcopy(body), query, limit))
        if (method, path) == ("GET", "/info"):
            return self.reply(
                {
                    "Swarm": {
                        "LocalNodeState": "active",
                        "ControlAvailable": self.manager,
                        "NodeID": self.local_node,
                        "Cluster": {"ID": self.cluster},
                    }
                }
            )
        if (method, path) == ("GET", f"/nodes/{NODE}"):
            return self.reply(
                {
                    "ID": NODE,
                    "Status": {"State": self.owner_state},
                    "Spec": {"Availability": "active"},
                }
            )
        if (method, path) == ("GET", f"/networks/{NETWORK}"):
            return self.reply(
                {
                    "Id": NETWORK,
                    "Scope": "swarm",
                    "Driver": "overlay",
                    "Internal": self.network_internal,
                }
            )
        if method == "GET" and path.startswith("/volumes/"):
            volume = self.volumes.get(path.removeprefix("/volumes/"))
            return self.reply(volume, 200 if volume is not None else 404)
        if (
            method == "GET"
            and path.startswith("/services/")
            and not path.endswith("/logs")
        ):
            if self.override_service_read is not None:
                return self.override_service_read
            return self.reply(self.service, 200 if self.service else 404)
        if (method, path) == ("GET", "/tasks"):
            assert json.loads(query["filters"]) == {"service": [SERVICE]}
            return self.reply(self.tasks)
        if (method, path) == ("POST", "/services/create"):
            assert self.service is None
            self.service = {
                "ID": SERVICE,
                "Version": {"Index": 1},
                "Spec": deepcopy(body),
            }
            return self.reply({"ID": SERVICE}, 201)
        if (method, path) == ("POST", f"/services/{SERVICE}/update"):
            assert self.service is not None
            assert query == {"version": str(self.service["Version"]["Index"])}
            self.service["Version"]["Index"] += 1
            if self.conflicts:
                return self.conflicts.pop(0)
            self.service["Spec"] = deepcopy(body)
            return (200, b"")
        if (method, path) == ("DELETE", f"/services/{SERVICE}"):
            self.service = None
            return (200, b"")
        if (method, path) == ("GET", f"/services/{SERVICE}/logs"):
            return (200, self.frames[: limit + 1])
        raise AssertionError((method, path))

    @staticmethod
    def reply(payload, status=200):
        return (status, json.dumps(payload).encode())

    def writes(self):
        return [call for call in self.calls if call[0] != "GET"]

    def task(
        self,
        status,
        *,
        desired="running",
        node=NODE,
        generation=1,
        index=1,
        image=IMAGE,
    ):
        return {
            "ID": f"task-{index}",
            "Version": {"Index": index},
            "ServiceID": SERVICE,
            "NodeID": node,
            "DesiredState": desired,
            "Status": {"State": status},
            "Spec": {"ForceUpdate": generation, "ContainerSpec": {"Image": image}},
        }


class SwarmRuntimeTest(unittest.TestCase):
    def setUp(self):
        self.engine = EngineDouble()
        self.runtime = SwarmRuntime(
            cluster_id=CLUSTER,
            node_id=NODE,
            namespace="test",
            network_id=NETWORK,
            request=self.engine,
        )

    def apply(self, *, running=False, generation=1, image=IMAGE):
        self.runtime.apply(SLUG, image=image, running=running, generation=generation)

    def state(self, expected, image=IMAGE):
        self.assertEqual(
            self.runtime.observe(SLUG), {"state": expected, "image": image}
        )

    def test_install_start_restart_and_stop_are_idempotent(self):
        self.assertIsNone(self.runtime.observe(SLUG))
        self.apply()
        self.apply()
        self.assertEqual(len(self.engine.writes()), 1)
        spec = self.engine.service["Spec"]
        self.assertEqual(spec["Mode"], {"Replicated": {"Replicas": 0}})
        self.assertEqual(spec["UpdateConfig"]["Order"], "stop-first")
        self.assertEqual(spec["TaskTemplate"]["ForceUpdate"], 1)
        self.assertEqual(
            spec["TaskTemplate"]["Placement"]["Constraints"], [f"node.id=={NODE}"]
        )
        self.assertEqual(spec["TaskTemplate"]["Networks"], [{"Target": NETWORK}])
        container = spec["TaskTemplate"]["ContainerSpec"]
        self.assertEqual(container["Image"], IMAGE)
        self.assertEqual(container["CapabilityDrop"], ["ALL"])
        self.assertFalse(container.get("Mounts"))
        self.assertFalse(container.get("CapabilityAdd"))
        self.assertFalse(container.get("Devices"))
        self.assertFalse(spec.get("EndpointSpec", {}).get("Ports"))
        self.state("stopped")
        self.apply(running=True)
        self.apply(running=True)
        self.state("starting")
        self.engine.tasks = [self.engine.task("running")]
        self.state("started")
        self.apply(running=True, generation=2)
        self.apply(running=True, generation=2)
        self.state("starting")
        self.engine.tasks = [self.engine.task("running", generation=2)]
        self.state("started")
        self.apply(generation=2)
        self.apply(generation=2)
        self.state("stopping")
        self.engine.tasks = [
            self.engine.task("shutdown", desired="shutdown", generation=2)
        ]
        self.state("stopped")
        self.assertEqual(len(self.engine.writes()), 4)

    def test_rejects_unpinned_image_and_unapproved_overlay_before_writing(self):
        with self.assertRaises(ValueError):
            self.apply(image="example.test/approved:latest")
        self.assertEqual(self.engine.calls, [])
        self.engine.network_internal = False
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        self.assertEqual(self.engine.writes(), [])

    def test_successful_but_empty_engine_reply_is_not_service_absence(self):
        self.engine.override_service_read = (200, b"null")
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        self.assertEqual(self.engine.writes(), [])

    def test_privileged_spec_drift_is_not_reconciled_as_an_owned_service(self):
        self.apply()
        self.engine.service["Spec"]["TaskTemplate"]["ContainerSpec"]["Mounts"] = [
            {"Type": "bind", "Source": "/host/path", "Target": "/data"}
        ]
        with self.assertRaises(SwarmRuntimeError):
            self.apply(running=True)
        self.assertEqual(len(self.engine.writes()), 1)

    def test_no_adoption_or_mutation_outside_the_configured_scope(self):
        self.engine.cluster = "different-cluster"
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        self.engine.cluster = CLUSTER
        self.engine.manager = False
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        self.engine.manager = True
        self.apply()
        self.engine.service["Spec"]["Labels"].clear()
        for operation in (
            self.apply,
            lambda: self.runtime.observe(SLUG),
            lambda: self.runtime.remove(SLUG),
            lambda: self.runtime.logs(SLUG, 10),
        ):
            with self.assertRaises(SwarmRuntimeError):
                operation()
        self.assertEqual(len(self.engine.writes()), 1)

    def test_lost_or_foreign_task_owner_cannot_be_removed_or_replaced(self):
        self.apply()
        self.engine.owner_state = "down"
        self.state("unknown")
        with self.assertRaises(SwarmRuntimeError):
            self.apply(running=True)
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.remove(SLUG)
        self.engine.owner_state = "ready"
        self.engine.tasks = [self.engine.task("running", node="other-node")]
        self.state("unknown")
        with self.assertRaises(SwarmRuntimeError):
            self.apply(running=True)
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.remove(SLUG)
        self.assertEqual(len(self.engine.writes()), 1)

    def test_stopped_desired_state_does_not_mean_the_old_task_exited(self):
        self.apply()
        self.engine.tasks = [self.engine.task("running", desired="shutdown")]
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.remove(SLUG)
        self.engine.tasks = [self.engine.task("shutdown", desired="shutdown")]
        self.runtime.remove(SLUG)
        self.runtime.remove(SLUG)
        self.assertIsNone(self.runtime.observe(SLUG))
        self.assertEqual(
            [call[1] for call in self.engine.writes()],
            ["/services/create", f"/services/{SERVICE}"],
        )

    def test_version_conflict_rechecks_fresh_version_and_keeps_newer_generation(self):
        self.apply()
        self.engine.conflicts = [
            (409, b""),
            (500, b'{"message":"update out of sequence"}'),
        ]
        self.apply(running=True, generation=2, image=NEXT_IMAGE)
        writes = self.engine.writes()
        self.assertEqual(
            [call[3] for call in writes[1:]],
            [{"version": "1"}, {"version": "2"}, {"version": "3"}],
        )
        self.state("starting", image=NEXT_IMAGE)
        with self.assertRaises(SwarmRuntimeError):
            self.apply(generation=1)
        self.assertEqual(len(self.engine.writes()), 4)

    def test_task_failure_is_observable_for_the_current_generation(self):
        self.apply(running=True)
        self.engine.tasks = [self.engine.task("failed", desired="shutdown")]
        self.state("error")
        self.apply(running=True, generation=2)
        self.state("starting")

    def test_logs_demultiplex_and_bound_lines(self):
        self.apply(running=True)
        self.engine.frames = self.frame(1, b"one\n") + self.frame(2, b"two\nthree\n")
        self.assertEqual(self.runtime.logs(SLUG, 2), "two\nthree\n")
        method, path, _, query, limit = self.engine.calls[-1]
        self.assertEqual((method, path), ("GET", f"/services/{SERVICE}/logs"))
        self.assertEqual(query["follow"], "false")
        self.assertEqual(query["tail"], "2")
        self.engine.frames = self.frame(1, b"x" * (limit + 50))
        self.assertLessEqual(len(self.runtime.logs(SLUG, 2).encode()), limit)
        self.engine.frames = struct.pack(">B3xI", 2, 5) + b"short"[:-1]
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.logs(SLUG, 10)

    @staticmethod
    def frame(stream, payload):
        return struct.pack(">B3xI", stream, len(payload)) + payload


class EmqxSwarmRuntimeTest(unittest.TestCase):
    def setUp(self):
        self.engine = EngineDouble()
        self.runtime = SwarmRuntime(
            cluster_id=CLUSTER,
            node_id=NODE,
            namespace="emqx-lab",
            network_id=NETWORK,
            emqx_slug=EMQX_SLUG,
            emqx_token=LAB_TOKEN,
            request=self.engine,
        )

    def provision(self):
        for suffix in ("data", "config"):
            name = f"hf-emqx-lab-emqx-{suffix}"
            self.engine.volumes[name] = {
                "Name": name,
                "Driver": "local",
                "Scope": "local",
                "Options": None,
                "Labels": {
                    "org.hassfleet.runtime": "swarm-v1",
                    "org.hassfleet.cluster": CLUSTER,
                    "org.hassfleet.node": NODE,
                    "org.hassfleet.namespace": "emqx-lab",
                    "org.hassfleet.app": EMQX_SLUG,
                    "org.hassfleet.volume": f"/{suffix}",
                },
            }

    def apply(self, *, image=EMQX_INDEX, running=False, generation=1, environment=()):
        self.runtime.apply(
            EMQX_SLUG,
            image=image,
            running=running,
            generation=generation,
            environment=environment,
        )

    def test_applies_only_operator_provisioned_local_profile_volumes(self):
        self.provision()
        self.apply()
        spec = self.engine.service["Spec"]
        self.assertEqual(spec["Mode"], {"Replicated": {"Replicas": 0}})
        self.assertEqual(spec["UpdateConfig"]["Order"], "stop-first")
        task = spec["TaskTemplate"]
        self.assertEqual(task["Networks"], [{"Target": NETWORK}])
        self.assertEqual(task["Placement"]["Constraints"], [f"node.id=={NODE}"])
        self.assertFalse(spec["EndpointSpec"].get("Ports"))
        self.assertEqual(task["ContainerSpec"]["CapabilityDrop"], ["ALL"])
        self.assertEqual(
            task["ContainerSpec"]["CapabilityAdd"], ["CHOWN", "SETUID", "SETGID"]
        )
        self.assertEqual(
            task["ContainerSpec"]["Mounts"],
            [
                {
                    "Type": "volume",
                    "Source": f"hf-emqx-lab-emqx-{suffix}",
                    "Target": f"/{suffix}",
                    "VolumeOptions": {"NoCopy": True},
                }
                for suffix in ("data", "config")
            ]
            + [
                {
                    "Type": "tmpfs",
                    "Target": "/var/lib/nginx",
                    "TmpfsOptions": {"SizeBytes": 16 * 1024 * 1024, "Mode": 0o755},
                }
            ],
        )
        self.assertEqual(self.runtime.observe(EMQX_SLUG)["state"], "stopped")
        self.runtime.remove(EMQX_SLUG)
        self.assertEqual(len(self.engine.volumes), 2)

    def test_refuses_missing_foreign_or_host_backed_volume_without_mutation(self):
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        self.provision()
        data = self.engine.volumes["hf-emqx-lab-emqx-data"]
        data["Options"] = {"type": "none", "o": "bind", "device": "/host"}
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        data["Options"] = {}
        data["Labels"]["org.hassfleet.node"] = "foreign-node"
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        self.assertEqual(self.engine.writes(), [])

    def test_refuses_a_remote_manager_for_node_local_volumes(self):
        self.provision()
        self.engine.local_node = "different-manager"
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        self.assertEqual(self.engine.writes(), [])

    def test_admits_exact_index_and_platform_pins_only(self):
        self.provision()
        for image in (IMAGE, "ghcr.io/hassio-addons/emqx:0.10.1"):
            with self.assertRaises(ValueError):
                self.apply(image=image)
        self.assertEqual(self.engine.calls, [])
        self.apply(image=EMQX_PLATFORM)
        self.assertEqual(self.runtime.observe(EMQX_SLUG)["image"], EMQX_PLATFORM)

    def test_options_apply_in_the_next_generation_and_credentials_are_runtime_supplied(
        self,
    ):
        self.provision()
        self.apply(environment=("EMQX_LOG__CONSOLE__LEVEL=warning",))
        container = self.engine.service["Spec"]["TaskTemplate"]["ContainerSpec"]
        self.assertEqual(
            container["Env"],
            [
                "SUPERVISOR_API=http://supervisor:8080",
                f"SUPERVISOR_TOKEN={LAB_TOKEN}",
                "EMQX_LOG__CONSOLE__LEVEL=warning",
            ],
        )
        with self.assertRaises(SwarmRuntimeError):
            self.apply(environment=("EMQX_LOG__CONSOLE__LEVEL=info",))
        self.apply(generation=2, environment=("EMQX_LOG__CONSOLE__LEVEL=info",))
        self.apply(generation=2, environment=("EMQX_LOG__CONSOLE__LEVEL=info",))
        self.assertEqual(len(self.engine.writes()), 2)
        self.assertEqual(
            self.engine.service["Spec"]["TaskTemplate"]["ContainerSpec"]["Env"][-1],
            "EMQX_LOG__CONSOLE__LEVEL=info",
        )

    def test_rejects_user_supplied_credentials_and_non_profile_environment(self):
        self.provision()
        for env in (
            (f"SUPERVISOR_TOKEN={LAB_TOKEN}",),
            ("SUPERVISOR_API=http://another-host:8080",),
            ("EMQX_DASHBOARD__DEFAULT_PASSWORD=not-admitted",),
            ("EMQX_LOG__CONSOLE__LEVEL=warning", "EMQX_LOG__CONSOLE__LEVEL=info"),
            ["EMQX_LOG__CONSOLE__LEVEL=warning"],
        ):
            with self.assertRaises(ValueError):
                self.apply(environment=env)
        self.assertEqual(self.engine.calls, [])

    def test_credential_drift_blocks_operations_and_logs_redact_lab_token(self):
        self.provision()
        self.apply()
        self.engine.frames = SwarmRuntimeTest.frame(
            1, f"lab token {LAB_TOKEN} end\n".encode()
        )
        self.assertEqual(self.runtime.logs(EMQX_SLUG, 1), "lab token [redacted] end\n")
        self.engine.service["Spec"]["TaskTemplate"]["ContainerSpec"]["Env"][1] = (
            "SUPERVISOR_TOKEN=" + "a" * 64
        )
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.logs(EMQX_SLUG, 1)
        with self.assertRaises(SwarmRuntimeError):
            self.apply()
        self.assertEqual(len(self.engine.writes()), 1)

    def test_rejects_published_port_drift_even_with_the_original_service_spec(self):
        self.provision()
        self.apply()
        self.engine.service["Endpoint"] = {
            "Ports": [{"TargetPort": 18083, "PublishedPort": 18083}]
        }
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.observe(EMQX_SLUG)
        self.assertEqual(len(self.engine.writes()), 1)

    def test_token_and_profile_must_be_explicit_and_coupled(self):
        common = {
            "cluster_id": CLUSTER,
            "node_id": NODE,
            "namespace": "emqx-lab",
            "network_id": NETWORK,
            "request": self.engine,
        }
        for kwargs in (
            {"emqx_slug": EMQX_SLUG},
            {"emqx_token": LAB_TOKEN},
            {"emqx_slug": EMQX_SLUG, "emqx_token": "too-short"},
            {"emqx_slug": SLUG, "emqx_token": LAB_TOKEN},
        ):
            with self.assertRaises(ValueError):
                SwarmRuntime(**common, **kwargs)
        runtime = SwarmRuntime(**common)
        with self.assertRaises(ValueError):
            runtime.apply(EMQX_SLUG, image=EMQX_INDEX, running=False, generation=1)
        self.assertEqual(self.engine.calls, [])

    def test_rejects_mount_drift_without_adopting_the_task(self):
        self.provision()
        self.apply()
        container = self.engine.service["Spec"]["TaskTemplate"]["ContainerSpec"]
        container["Mounts"][0]["Source"] = "wrong-volume"
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.observe(EMQX_SLUG)
        with self.assertRaises(SwarmRuntimeError):
            self.apply(running=True)
        self.assertEqual(len(self.engine.writes()), 1)

    def test_rejects_broader_caps_and_host_mount_in_place_of_nginx_tmpfs(self):
        self.provision()
        self.apply()
        container = self.engine.service["Spec"]["TaskTemplate"]["ContainerSpec"]
        container["CapabilityAdd"].append("DAC_OVERRIDE")
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.observe(EMQX_SLUG)
        container["CapabilityAdd"].pop()
        container["Mounts"][2] = {
            "Type": "bind",
            "Target": "/var/lib/nginx",
            "Source": "/var/lib/nginx",
        }
        with self.assertRaises(SwarmRuntimeError):
            self.runtime.observe(EMQX_SLUG)
        self.assertEqual(len(self.engine.writes()), 1)


if __name__ == "__main__":
    unittest.main()
