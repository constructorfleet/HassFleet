"""Apply admitted image-only app services to one explicitly selected Swarm node."""

from __future__ import annotations

import http.client
import json
import re
import socket
from dataclasses import dataclass
from hashlib import sha256
from os import PathLike, fspath
from pathlib import Path
from struct import unpack_from
from threading import Lock
from typing import Any, Protocol
from urllib.parse import quote, urlencode

from .emqx import EMQX_IMAGE, EMQX_SLUG, option_environment

API_VERSION = "v1.52"
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_LOG_BYTES = 256 * 1024
MAX_LOG_LINES = 500
UPDATE_ATTEMPTS = 3
IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
SLUG = re.compile(r"[a-z0-9]+(?:[_-][a-z0-9]+)*")
NAMESPACE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
DIGEST_IMAGE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_./:\[\]-]*@sha256:[0-9a-f]{64}")
TERMINAL = {"complete", "shutdown", "failed", "rejected", "remove"}
UNASSIGNED = {"new", "pending"}
LIVE = UNASSIGNED | {
    "assigned",
    "accepted",
    "preparing",
    "ready",
    "starting",
    "running",
}


EMQX_IMAGES = frozenset(
    {
        EMQX_IMAGE,
        (
            "ghcr.io/hassio-addons/emqx@sha256:"
            "605401c62ea02e7b26c1e65407d952266fdab18c145e2cb7f8fcadc36d088809"
        ),
        (
            "ghcr.io/hassio-addons/emqx@sha256:"
            "4e991dc64e70ae8480e0a569caaa1b94a856548a58423a065080d5186827a075"
        ),
    }
)
EMQX_CAPABILITIES = ("CHOWN", "SETUID", "SETGID")


class SwarmRuntimeError(RuntimeError):
    """An Engine operation failed or the app owner could not be verified."""


class EngineRequest(Protocol):
    def __call__(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        query: dict[str, str] | None = None,
        limit: int,
    ) -> tuple[int, bytes]: ...


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str):
        super().__init__("localhost", timeout=10)
        self.socket_path = socket_path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)


def _unix_request(socket_path: str) -> EngineRequest:
    def request(method, path, *, body=None, query=None, limit):
        target = f"/{API_VERSION}{path}"
        if query:
            target = f"{target}?{urlencode(query)}"
        payload = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        connection = _UnixConnection(socket_path)
        try:
            connection.request(method, target, body=payload, headers=headers)
            response = connection.getresponse()
            return response.status, response.read(limit + 1)
        finally:
            connection.close()

    return request


@dataclass(frozen=True)
class _Service:
    id: str
    version: int
    image: str
    replicas: int
    generation: int
    environment: tuple[str, ...]


class SwarmRuntime:
    """Use a dedicated manager endpoint with one immutable cluster/node assignment.

    Observations are Engine snapshots. Run one writer per namespace. Node readiness
    is not independent fencing and never permits reassignment to a different node.
    Transport calls have a 10-second socket timeout. Writes wait for Engine
    acceptance only; the controller observes the asynchronous task transition.
    """

    def __init__(
        self,
        *,
        cluster_id: str,
        node_id: str,
        namespace: str,
        socket_path: str | PathLike[str] | None = None,
        network_id: str | None = None,
        emqx_slug: str | None = None,
        emqx_token: str | None = None,
        request: EngineRequest | None = None,
    ):
        for identifier in (
            cluster_id,
            node_id,
            network_id if network_id is not None else "none",
        ):
            if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier):
                raise ValueError("Invalid Swarm identifier")
        if not isinstance(namespace, str) or not NAMESPACE.fullmatch(namespace):
            raise ValueError("Invalid Swarm namespace")
        if emqx_slug is not None and (emqx_slug != EMQX_SLUG or network_id is None):
            raise ValueError(
                "The EMQX lab profile requires the canonical app and a private overlay"
            )
        if (emqx_slug is None) != (emqx_token is None) or (
            emqx_token is not None
            and (
                not isinstance(emqx_token, str)
                or re.fullmatch(r"[0-9a-fA-F]{64}", emqx_token) is None
            )
        ):
            raise ValueError("The EMQX lab profile requires its own 64-hex token")
        if (request is None) == (socket_path is None):
            raise ValueError(
                "Provide exactly one explicit Engine socket or request transport"
            )
        if request is None:
            if socket_path is None or not Path(socket_path).is_absolute():
                raise ValueError("Engine socket path must be absolute")
            request = _unix_request(fspath(socket_path))
        self.request = request
        self.cluster_id = cluster_id
        self.node_id = node_id
        self.namespace = namespace
        self.network_id = network_id
        self.emqx_slug = emqx_slug
        self._emqx_token = emqx_token
        self._lock = Lock()

    def observe(self, slug: str) -> dict[str, str] | None:
        """Read task state. Only a verified service lookup returning 404 is absence."""
        name = self._name(slug)
        self._check_manager(slug)
        service = self._service(slug, name)
        if service is None:
            return None
        state = "unknown"
        if self._node_ready():
            tasks = self._tasks(service)
            if tasks is not None:
                state = self._state(service, tasks)
        return {"state": state, "image": service.image}

    def apply(
        self,
        slug: str,
        *,
        image: str,
        running: bool,
        generation: int,
        environment: tuple[str, ...] = (),
    ) -> None:
        name = self._name(slug)
        if not self._profile_image(slug, image):
            raise ValueError("App image must match the exact runtime profile")
        self._check_environment(slug, environment)
        if (
            type(running) is not bool
            or type(generation) is not int
            or not 0 <= generation < 2**64
        ):
            raise ValueError("Invalid Swarm lifecycle intent")
        with self._lock:
            self._apply(slug, name, image, int(running), generation, environment)

    def _apply(self, slug, name, image, replicas, generation, environment) -> None:
        desired = self._spec(slug, name, image, replicas, generation, environment)
        existing_id = None
        for _ in range(UPDATE_ATTEMPTS):
            self._check_manager(slug)
            service = self._service(slug, name)
            if existing_id and (service is None or service.id != existing_id):
                raise SwarmRuntimeError(
                    "Managed Swarm service changed identity during update"
                )
            if not self._node_ready():
                raise SwarmRuntimeError("Pinned Swarm node is unavailable")
            self._check_network()
            if service is None:
                if slug == self.emqx_slug:
                    self._check_emqx_volumes()
                status, _ = self._request("POST", "/services/create", body=desired)
                if status == 201:
                    return
                if status != 409:
                    raise _engine_error("create service", status)
                continue
            existing_id = service.id
            tasks = self._tasks(service)
            if tasks is None:
                raise SwarmRuntimeError("App task ownership is uncertain")
            if generation < service.generation:
                raise SwarmRuntimeError("Refusing a stale Swarm generation")
            if generation == service.generation and service.environment != environment:
                raise SwarmRuntimeError(
                    "App environment changed without a new generation"
                )
            if (
                service.image,
                service.replicas,
                service.generation,
                service.environment,
            ) == (
                image,
                replicas,
                generation,
                environment,
            ):
                return
            status, raw = self._request(
                "POST",
                f"/services/{service.id}/update",
                body=desired,
                query={"version": str(service.version)},
            )
            if status == 200:
                return
            if status != 409 and not _version_conflict(status, raw):
                raise _engine_error("update service", status)
        raise SwarmRuntimeError(
            "Swarm service changed concurrently; retry reconciliation"
        )

    def remove(self, slug: str) -> None:
        """Remove a stopped service once every observed task is terminal."""
        name = self._name(slug)
        with self._lock:
            self._check_manager(slug)
            service = self._service(slug, name)
            if service is None:
                return
            if not self._node_ready():
                raise SwarmRuntimeError("Pinned Swarm node is unavailable")
            tasks = self._tasks(service)
            if tasks is None or self._state(service, tasks) != "stopped":
                raise SwarmRuntimeError(
                    "Stop the service and verify every task has exited first"
                )
            status, _ = self._request("DELETE", f"/services/{service.id}")
            if status not in {200, 204, 404}:
                raise _engine_error("remove service", status)

    def logs(self, slug: str, lines: int) -> str:
        """Read a bounded, non-following stdout/stderr snapshot."""
        name = self._name(slug)
        if type(lines) is not int or not 1 <= lines <= MAX_LOG_LINES:
            raise ValueError(f"Log lines must be between 1 and {MAX_LOG_LINES}")
        self._check_manager(slug)
        service = self._service(slug, name)
        if service is None:
            raise SwarmRuntimeError("App service does not exist")
        if not self._node_ready() or self._tasks(service) is None:
            raise SwarmRuntimeError("App log ownership is uncertain")
        status, raw = self._request(
            "GET",
            f"/services/{service.id}/logs",
            query={
                "stdout": "true",
                "stderr": "true",
                "follow": "false",
                "tail": str(lines),
            },
            limit=MAX_LOG_BYTES,
        )
        if status != 200:
            raise _engine_error("read service logs", status)
        text = _decode_logs(raw, lines)
        if slug == self.emqx_slug and self._emqx_token is not None:
            return text.replace(self._emqx_token, "[redacted]")
        return text

    def _name(self, slug: str) -> str:
        if not isinstance(slug, str) or len(slug) > 128 or not SLUG.fullmatch(slug):
            raise ValueError("Invalid app slug")
        if slug == EMQX_SLUG and self.emqx_slug is None:
            raise ValueError("EMQX requires explicit lab profile admission")
        readable = slug.replace("_", "-")[:8].rstrip("-")
        slug_hash = sha256(slug.encode()).hexdigest()[:18]
        return f"hf-{self.namespace}-{readable}-{slug_hash}"

    def _labels(self, slug: str) -> dict[str, str]:
        return {
            "org.hassfleet.runtime": "swarm-v1",
            "org.hassfleet.cluster": self.cluster_id,
            "org.hassfleet.node": self.node_id,
            "org.hassfleet.namespace": self.namespace,
            "org.hassfleet.app": slug,
        }

    def _profile_image(self, slug, image):
        if not _is_digest(image):
            return False
        if slug == self.emqx_slug:
            return image in EMQX_IMAGES
        return image not in EMQX_IMAGES

    def _check_environment(self, slug, environment):
        if type(environment) is not tuple:
            raise ValueError("App environment must be a tuple of admitted assignments")
        if not environment:
            return
        if slug != self.emqx_slug or len(environment) != 1:
            raise ValueError("App environment is outside the admitted runtime profile")
        (entry,) = environment
        if not isinstance(entry, str) or len(entry) > 40:
            raise ValueError("App environment entry is invalid")
        name, _, value = entry.partition("=")
        if (
            option_environment({"env_vars": [{"name": name, "value": value}]})
            != environment
        ):
            raise ValueError("App environment entry is invalid")

    def _emqx_credentials(self):
        return [
            "SUPERVISOR_API=http://supervisor:8080",
            f"SUPERVISOR_TOKEN={self._emqx_token}",
        ]

    def _emqx_volumes(self):
        return [
            {
                "Type": "volume",
                "Source": f"hf-{self.namespace}-emqx-{suffix}",
                "Target": f"/{suffix}",
                "VolumeOptions": {"NoCopy": True},
            }
            for suffix in ("data", "config")
        ]

    def _emqx_mounts(self):
        return [
            *self._emqx_volumes(),
            {
                "Type": "tmpfs",
                "Target": "/var/lib/nginx",
                # Moby mounts an unmodified Linux tmpfs with noexec, nosuid and nodev.
                "TmpfsOptions": {"SizeBytes": 16 * 1024 * 1024, "Mode": 0o755},
            },
        ]

    def _check_emqx_volumes(self):
        for mount in self._emqx_volumes():
            name = mount["Source"]
            volume = _object(self._read(f"/volumes/{name}", allow_absent=True))
            expected_labels = {
                **self._labels(self.emqx_slug),
                "org.hassfleet.volume": mount["Target"],
            }
            actual_labels = _object(volume.get("Labels"))
            if (
                volume.get("Name") != name
                or volume.get("Driver") != "local"
                or volume.get("Scope") != "local"
                or volume.get("Options") not in (None, {})
                or volume.get("ClusterVolume") is not None
                or any(
                    actual_labels.get(key) != value
                    for key, value in expected_labels.items()
                )
            ):
                raise SwarmRuntimeError(
                    "EMQX needs both operator-provisioned local volumes"
                )

    def _spec(self, slug, name, image, replicas, generation, environment):
        task = {
            "ContainerSpec": {
                "Image": image,
                "CapabilityDrop": ["ALL"],
                "Privileges": {"NoNewPrivileges": True},
                "StopGracePeriod": 30_000_000_000,
            },
            "Placement": {"Constraints": [f"node.id=={self.node_id}"]},
            "ForceUpdate": generation,
            "LogDriver": {
                "Name": "json-file",
                "Options": {"max-size": "1m", "max-file": "2"},
            },
        }
        if slug == self.emqx_slug:
            task["ContainerSpec"]["CapabilityAdd"] = list(EMQX_CAPABILITIES)
            task["ContainerSpec"]["Mounts"] = self._emqx_mounts()
            task["ContainerSpec"]["Env"] = [*self._emqx_credentials(), *environment]
        if self.network_id is not None:
            task["Networks"] = [{"Target": self.network_id}]
        return {
            "Name": name,
            "Labels": self._labels(slug),
            "Mode": {"Replicated": {"Replicas": replicas}},
            "TaskTemplate": task,
            "UpdateConfig": {"Order": "stop-first", "FailureAction": "pause"},
            "RollbackConfig": {"Order": "stop-first"},
            "EndpointSpec": {"Mode": "dnsrr"},
        }

    def _request(self, method, path, *, body=None, query=None, limit=MAX_JSON_BYTES):
        try:
            return self.request(method, path, body=body, query=query, limit=limit)
        except (OSError, http.client.HTTPException) as exc:
            raise SwarmRuntimeError("Docker Engine connection failed") from exc

    def _read(self, path, *, query=None, allow_absent=False):
        status, raw = self._request("GET", path, query=query)
        if status == 404 and allow_absent:
            return None
        if status != 200:
            raise _engine_error("read Swarm state", status)
        if len(raw) > MAX_JSON_BYTES:
            raise SwarmRuntimeError(
                "Docker Engine response exceeds the state read limit"
            )
        try:
            state = json.loads(raw)
        except ValueError as exc:
            raise SwarmRuntimeError("Docker Engine returned invalid JSON") from exc
        if state is None:
            raise SwarmRuntimeError("Docker Engine returned an empty state")
        return state

    def _check_manager(self, slug):
        info = _object(self._read("/info"))
        swarm = _object(info.get("Swarm"))
        if (
            swarm.get("LocalNodeState") != "active"
            or swarm.get("ControlAvailable") is not True
            or _object(swarm.get("Cluster")).get("ID") != self.cluster_id
            or (slug == self.emqx_slug and swarm.get("NodeID") != self.node_id)
        ):
            raise SwarmRuntimeError(
                "Endpoint is not a manager for the configured Swarm"
            )

    def _node_ready(self):
        node = _object(
            self._read(f"/nodes/{quote(self.node_id, safe='')}", allow_absent=True)
        )
        return (
            node.get("ID") == self.node_id
            and _object(node.get("Status")).get("State") == "ready"
            and _object(node.get("Spec")).get("Availability") == "active"
        )

    def _check_network(self):
        if self.network_id is None:
            return
        network = _object(
            self._read(
                f"/networks/{quote(self.network_id, safe='')}", allow_absent=True
            )
        )
        if (
            network.get("Id") != self.network_id
            or network.get("Scope") != "swarm"
            or network.get("Driver") != "overlay"
            or network.get("Internal") is not True
            or network.get("Ingress")
        ):
            raise SwarmRuntimeError(
                "Configured app network is not a private Swarm overlay"
            )

    def _service(self, slug, name) -> _Service | None:
        response = self._read(f"/services/{quote(name, safe='')}", allow_absent=True)
        if response is None:
            return None
        service = _object(response)
        spec = _object(service.get("Spec"))
        labels = _object(spec.get("Labels"))
        if spec.get("Name") != name or any(
            labels.get(key) != value for key, value in self._labels(slug).items()
        ):
            raise SwarmRuntimeError(
                "Refusing to adopt a service outside the configured app scope"
            )
        task = _object(spec.get("TaskTemplate"))
        container = _object(task.get("ContainerSpec"))
        replicas = _object(_object(spec.get("Mode")).get("Replicated")).get("Replicas")
        generation = task.get("ForceUpdate", 0)
        image = container.get("Image")
        service_id = service.get("ID")
        version = _object(service.get("Version")).get("Index")
        if (
            not isinstance(service_id, str)
            or not IDENTIFIER.fullmatch(service_id)
            or type(version) is not int
            or version < 1
            or type(replicas) is not int
            or replicas not in {0, 1}
            or type(generation) is not int
            or not 0 <= generation < 2**64
            or not self._profile_image(slug, image)
        ):
            raise SwarmRuntimeError("Managed service has invalid Swarm state")
        environment = ()
        if slug == self.emqx_slug:
            endpoint = _object(service.get("Endpoint"))
            if endpoint.get("Ports") or _object(endpoint.get("Spec")).get("Ports"):
                raise SwarmRuntimeError("Managed EMQX service has a published port")
            raw_environment = container.get("Env")
            if (
                not isinstance(raw_environment, list)
                or raw_environment[:2] != self._emqx_credentials()
            ):
                raise SwarmRuntimeError("Managed EMQX gateway credentials changed")
            environment = tuple(raw_environment[2:])
            try:
                self._check_environment(slug, environment)
            except ValueError as exc:
                raise SwarmRuntimeError(
                    "Managed EMQX environment is outside the profile"
                ) from exc
        if not self._safe_spec(slug, spec, task, container):
            raise SwarmRuntimeError(
                "Managed service is outside the pinned runtime profile"
            )
        if slug == self.emqx_slug:
            self._check_emqx_volumes()
        return _Service(service_id, version, image, replicas, generation, environment)

    def _safe_spec(self, slug, spec, task, container):
        networks = [{"Target": self.network_id}] if self.network_id is not None else []
        capabilities = list(EMQX_CAPABILITIES) if slug == self.emqx_slug else []
        privileges = _object(container.get("Privileges"))
        endpoint = _object(spec.get("EndpointSpec"))
        reservations = _object(_object(task.get("Resources")).get("Reservations"))
        return (
            _object(task.get("Placement")).get("Constraints")
            == [f"node.id=={self.node_id}"]
            and (task.get("Networks") or []) == networks
            and not spec.get("Networks")
            and endpoint.get("Mode") == "dnsrr"
            and not endpoint.get("Ports")
            and task.get("Runtime") in (None, "", "container")
            and not task.get("PluginSpec")
            and not task.get("NetworkAttachmentSpec")
            and not reservations.get("GenericResources")
            and _object(spec.get("UpdateConfig")).get("Order") == "stop-first"
            and _object(spec.get("RollbackConfig")).get("Order") == "stop-first"
            and container.get("CapabilityDrop") == ["ALL"]
            and (container.get("CapabilityAdd") or []) == capabilities
            and privileges.get("NoNewPrivileges") is True
            and not any(
                privileges.get(name)
                for name in ("CredentialSpec", "SELinuxContext", "Seccomp", "AppArmor")
            )
            and not any(
                container.get(name)
                for name in (
                    "Devices",
                    "Secrets",
                    "Configs",
                    "Privileged",
                    "TTY",
                )
            )
            and self._safe_mounts(slug, container)
        )

    def _safe_mounts(self, slug, container):
        mounts = container.get("Mounts")
        if slug != self.emqx_slug:
            return not mounts
        expected = self._emqx_mounts()
        if not isinstance(mounts, list) or len(mounts) != len(expected):
            return False
        for actual, required in zip(mounts, expected, strict=True):
            if (
                not isinstance(actual, dict)
                or actual.get("ReadOnly", False) is not False
                or {key: value for key, value in actual.items() if key != "ReadOnly"}
                != required
            ):
                return False
        return not any(
            container.get(field)
            for field in (
                "Command",
                "Args",
                "User",
                "Groups",
                "Sysctls",
                "DNSConfig",
                "Hosts",
            )
        )

    def _tasks(self, service):
        filters = json.dumps({"service": [service.id]})
        tasks = self._read("/tasks", query={"filters": filters})
        if not isinstance(tasks, list):
            return None
        assigned_live = 0
        for task in tasks:
            if not isinstance(task, dict) or task.get("ServiceID") != service.id:
                return None
            state = _object(task.get("Status")).get("State")
            desired = task.get("DesiredState")
            node = task.get("NodeID")
            if (
                not isinstance(state, str)
                or not isinstance(desired, str)
                or state not in LIVE | TERMINAL
                or desired not in LIVE | TERMINAL
            ):
                return None
            if node != self.node_id and (node or state in LIVE - UNASSIGNED):
                return None
            if node == self.node_id and state in LIVE - UNASSIGNED:
                assigned_live += 1
        return tasks if assigned_live <= 1 else None

    @staticmethod
    def _state(service, tasks):
        live = [task for task in tasks if task["Status"]["State"] in LIVE]
        if service.replicas == 0:
            return "stopping" if live else "stopped"
        current = [
            task
            for task in tasks
            if _object(task.get("Spec")).get("ForceUpdate", 0) == service.generation
            and _object(_object(task.get("Spec")).get("ContainerSpec")).get("Image")
            == service.image
        ]
        if any(
            task["Status"]["State"] == "running" and task["DesiredState"] == "running"
            for task in current
        ):
            return "started"
        if live:
            return "starting"
        if any(task["Status"]["State"] in {"failed", "rejected"} for task in current):
            return "error"
        return "starting"


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def _is_digest(image) -> bool:
    return (
        isinstance(image, str)
        and len(image) <= 512
        and DIGEST_IMAGE.fullmatch(image) is not None
    )


def _engine_error(action: str, status: int) -> SwarmRuntimeError:
    return SwarmRuntimeError(f"Docker Engine could not {action} (HTTP {status})")


def _version_conflict(status: int, raw: bytes) -> bool:
    if status != 500 or len(raw) > 4_096:
        return False
    try:
        message = _object(json.loads(raw)).get("message")
    except ValueError:
        return False
    return isinstance(message, str) and "update out of sequence" in message.lower()


def _decode_logs(raw: bytes, lines: int) -> str:
    truncated = len(raw) > MAX_LOG_BYTES
    data = raw[:MAX_LOG_BYTES]
    offset = 0
    output = bytearray()
    while offset < len(data):
        if len(data) - offset < 8:
            if truncated:
                break
            raise SwarmRuntimeError("Incomplete Docker log frame header")
        stream, reserved, size = unpack_from(">B3sI", data, offset)
        if stream not in {1, 2} or reserved != bytes(3):
            raise SwarmRuntimeError("Unexpected Docker log stream frame")
        offset += 8
        end = offset + size
        if end > len(data) and not truncated:
            raise SwarmRuntimeError("Incomplete Docker log frame payload")
        output.extend(data[offset:end])
        offset = end
    decoded = output.decode("utf-8", errors="replace")
    tail = "".join(decoded.splitlines(keepends=True)[-lines:])
    return tail.encode()[:MAX_LOG_BYTES].decode("utf-8", errors="ignore")
