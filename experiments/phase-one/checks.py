"""Stage a synthetic catalog and check the controller HTTP and Engine boundaries."""

import argparse
import hashlib
import json
import os
import secrets
import sys
from http.client import HTTPConnection
from ipaddress import IPv4Address
from pathlib import Path

APP = "local_whoami"
CURRENT = "1.10.4"
NEXT = "1.11.0"
IMAGE = "docker.io/traefik/whoami@sha256:"
IMAGES = {
    CURRENT: IMAGE + "1699d99cb4b9acc17f74ca670b3d8d0b7ba27c948b3445f0593b58ebece92f04",
    NEXT: IMAGE + "200689790a0a0ea48ca45992e0450bc26ccab5307375b41c84dfc4f2475937ab",
}
PORT = 19181
SOCKET = "/manager/docker.sock"


def write_snapshot(root, config, version):
    manifest = f"""name: HassFleet synthetic whoami
description: Disposable Phase 1 acceptance fixture
slug: whoami
version: {version}
arch: [aarch64, amd64]
image: docker.io/traefik/whoami
"""
    destination = root / "repo/whoami/config.yaml"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(manifest)
    # These local test snapshots have content identifiers. The runtime does not
    # fetch this example.invalid repository.
    config["repositories"][0]["revision"] = hashlib.sha1(
        manifest.encode(), usedforsecurity=False
    ).hexdigest()
    (root / "config.json").write_text(json.dumps(config))


def configure(root, architecture, cluster_id, node_id, network_id, namespace):
    token_file = root / "core-token"
    with os.fdopen(
        os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as token:
        token.write(secrets.token_hex(32) + "\n")
    config = {
        "repositories": [
            {
                "id": "local",
                "url": "https://example.invalid/apps",
                "root": str(root / "repo"),
                "name": "Synthetic Phase 1 fixture",
            }
        ],
        "admissions": {APP: IMAGES},
        "state": str(root / "state.sqlite3"),
        "arch": architecture,
        "listen": {"host": "127.0.0.1", "port": PORT},
        "core_token_file": str(token_file),
        "swarm": {
            "socket_path": SOCKET,
            "cluster_id": cluster_id,
            "node_id": node_id,
            "namespace": namespace,
            "network_id": network_id,
        },
    }
    write_snapshot(root, config, CURRENT)


def upgrade(root):
    config = json.loads((root / "config.json").read_text())
    write_snapshot(root, config, NEXT)


def verify_service(service, network_id, version, replicas):
    spec = service["Spec"]
    task = spec["TaskTemplate"]
    container = task["ContainerSpec"]
    if spec["Mode"]["Replicated"]["Replicas"] != replicas:
        raise ValueError("Unexpected desired replica count")
    if container["Image"].partition("@")[2] != IMAGES[version].partition("@")[2]:
        raise ValueError("Unexpected app image digest")
    networks = task.get("Networks") or spec.get("Networks") or []
    if [network["Target"] for network in networks] != [network_id]:
        raise ValueError("App service must use only the private smoke overlay")
    if (spec.get("EndpointSpec") or {}).get("Ports") or (
        service.get("Endpoint") or {}
    ).get("Ports"):
        raise ValueError("App service published a port")
    if (
        container.get("Mounts")
        or container.get("CapabilityAdd")
        or container.get("Privileged")
    ):
        raise ValueError("App service received mounts or elevated privileges")


def request(
    root,
    method,
    path,
    credentials,
    contains,
    logs,
    version,
    body=None,
    *,
    host="127.0.0.1",
):
    config = json.loads((root / "config.json").read_text())
    address = IPv4Address(host)
    if (
        not address.is_private
        or address.is_unspecified
        or config["listen"] != {"host": host, "port": PORT}
    ):
        raise ValueError("Unexpected smoke API endpoint")
    headers = {"Content-Type": "application/json"}
    if credentials == "owner":
        token = (root / "core-token").read_text().strip()
        headers["Authorization"] = "Bearer " + token
    elif credentials == "wrong":
        headers["Authorization"] = "Bearer " + "0" * 64
    connection = HTTPConnection(host, PORT, timeout=4)
    try:
        connection.request(
            method, path, (body or "{}") if method == "POST" else None, headers
        )
        response = connection.getresponse()
        status = response.status
        body = response.read(1024 * 1024).decode(errors="replace")
    finally:
        connection.close()
    if credentials != "owner":
        if status not in (401, 403):
            raise ValueError(f"Unauthorized {method} {path} returned HTTP {status}")
        return
    if not 200 <= status < 300:
        raise ValueError(f"{method} {path} returned HTTP {status}")
    if not logs:
        envelope = json.loads(body)
        if envelope["result"] != "ok" or "data" not in envelope:
            raise ValueError(f"Unexpected success envelope for {method} {path}")
        if version and envelope["data"]["version"] != version:
            raise ValueError(f"Unexpected installed version in {method} {path}")
    for marker in contains:
        if marker not in body:
            raise ValueError(f"Expected marker {marker!r} in {method} {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("configure")
    stage.add_argument("root", type=Path)
    stage.add_argument("architecture")
    stage.add_argument("cluster_id")
    stage.add_argument("node_id")
    stage.add_argument("network_id")
    stage.add_argument("namespace")
    refresh = commands.add_parser("upgrade")
    refresh.add_argument("root", type=Path)
    commands.add_parser("images")
    service = commands.add_parser("service")
    service.add_argument("network_id")
    service.add_argument("version", choices=IMAGES)
    service.add_argument("replicas", type=int)
    api = commands.add_parser("request")
    api.add_argument("root", type=Path)
    api.add_argument("method", choices=("GET", "POST"))
    api.add_argument("path")
    api.add_argument(
        "--credentials", choices=("owner", "wrong", "none"), default="owner"
    )
    api.add_argument("--contains", action="append", default=[])
    api.add_argument("--logs", action="store_true")
    api.add_argument("--version")
    api.add_argument("--json", dest="body")
    api.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    if args.command == "configure":
        configure(
            args.root,
            args.architecture,
            args.cluster_id,
            args.node_id,
            args.network_id,
            args.namespace,
        )
    elif args.command == "upgrade":
        upgrade(args.root)
    elif args.command == "images":
        print(*IMAGES.values(), sep="\n")
    elif args.command == "service":
        (spec,) = json.load(sys.stdin)
        verify_service(spec, args.network_id, args.version, args.replicas)
    else:
        request(
            args.root,
            args.method,
            args.path,
            args.credentials,
            args.contains,
            args.logs,
            args.version,
            args.body,
            host=args.host,
        )


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
