"""Authenticated EMQX REST bootstrap and MQTT 3.1.1 lab assertions."""

import json
import secrets
import socket
import struct
import sys
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path

AUTH = "/api/v5/authentication"
AUTH_USERS = AUTH + "/password_based%3Abuilt_in_database/users"
TOPIC = "hassfleet/phase2/retention"
CLIENT_USER = "hassfleet-probe"


def api(host, method, path, status, *, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = HTTPConnection(host, 18083, timeout=8)
    try:
        request.request(
            method, path, json.dumps(data) if data is not None else None, headers
        )
        response = request.getresponse()
        payload = response.read(65536)
        if response.status != status:
            try:
                code = json.loads(payload).get("code", "unknown")
            except (ValueError, AttributeError):
                code = "unknown"
            raise RuntimeError(
                f"{method} {path}: HTTP {response.status}, expected {status}; {code}"
            )
        return json.loads(payload) if payload else None
    finally:
        request.close()


def dashboard_login(host, password, status=200):
    return api(
        host,
        "POST",
        "/api/v5/login",
        status,
        data={"username": "admin", "password": password},
    )


def provision(host, credentials):
    # This initial request happens entirely within the isolated broker overlay.
    initial_token = dashboard_login(host, "public")["token"]
    api(
        host,
        "POST",
        "/api/v5/users/admin/change_pwd",
        204,
        token=initial_token,
        data={"old_pwd": "public", "new_pwd": credentials["dashboard"]},
    )
    assert_dashboard(host, credentials)
    token = dashboard_login(host, credentials["dashboard"])["token"]
    api(
        host,
        "POST",
        AUTH,
        200,
        token=token,
        data={
            "mechanism": "password_based",
            "backend": "built_in_database",
            "user_id_type": "username",
            "password_hash_algorithm": {"name": "sha256", "salt_position": "suffix"},
            "enable": True,
        },
    )
    api(
        host,
        "POST",
        AUTH_USERS,
        201,
        token=token,
        data={
            "user_id": CLIENT_USER,
            "password": credentials["mqtt"],
            "is_superuser": False,
        },
    )


def assert_dashboard(host, credentials):
    if not dashboard_login(host, credentials["dashboard"]).get("token"):
        raise RuntimeError("Rotated dashboard login returned no token")
    dashboard_login(host, "public", 401)


def field(text):
    payload = text.encode()
    return struct.pack(">H", len(payload)) + payload


def send(sock, code, payload):
    size = len(payload)
    header = bytearray([code])
    while size >= 128:
        header.append((size % 128) | 128)
        size //= 128
    header.append(size)
    sock.sendall(header + payload)


def read(sock, size):
    output = bytearray()
    while len(output) < size:
        chunk = sock.recv(size - len(output))
        if not chunk:
            raise RuntimeError("Broker closed the synthetic MQTT connection")
        output.extend(chunk)
    return bytes(output)


def receive(sock):
    header = read(sock, 1)[0]
    size = 0
    for shift in (0, 7, 14, 21):
        octet = read(sock, 1)[0]
        size += (octet & 127) << shift
        if not octet & 128:
            if size <= 65536:
                return header, read(sock, size)
            break
    raise RuntimeError("Unexpected MQTT frame length")


@contextmanager
def mqtt(host, password, *, allowed):
    with socket.create_connection((host, 1883), timeout=5) as sock:
        fields = field("probe-" + secrets.token_hex(5))
        flags = 2
        if password is not None:
            fields += field(CLIENT_USER) + field(password)
            flags |= 0xC0
        send(sock, 0x10, field("MQTT") + bytes([4, flags, 0, 10]) + fields)
        kind, reply = receive(sock)
        valid = reply == b"\x00\x00" if allowed else reply in {b"\x00\x04", b"\x00\x05"}
        if kind != 0x20 or not valid:
            raise RuntimeError("Unexpected MQTT authentication outcome")
        yield sock
        if allowed:
            send(sock, 0xE0, b"")


def publish(host, password, marker):
    with mqtt(host, password, allowed=True) as sock:
        send(sock, 0x33, field(TOPIC) + b"\x00\x01" + marker.encode())
        if receive(sock) != (0x40, b"\x00\x01"):
            raise RuntimeError("Broker did not acknowledge the retained publish")


def subscribe(host, password, marker):
    with mqtt(host, password, allowed=True) as sock:
        send(sock, 0x82, b"\x00\x01" + field(TOPIC) + b"\x01")
        if receive(sock) != (0x90, b"\x00\x01\x01"):
            raise RuntimeError("Broker did not grant the requested subscription")
        kind, data = receive(sock)
        prefix = field(TOPIC)
        if (
            kind != 0x33
            or not data.startswith(prefix)
            or data[len(prefix) + 2 :] != marker.encode()
        ):
            raise RuntimeError(
                "Broker did not return the expected retained MQTT message"
            )
        send(sock, 0x40, data[len(prefix) : len(prefix) + 2])


def main():
    mode, host, marker = sys.argv[1:]
    credentials = json.loads(Path("/probe-secret/credentials.json").read_text())
    if mode == "setup":
        provision(host, credentials)
        print(
            "PASS rotated the stock dashboard login and enabled built-in MQTT authentication"
        )
        publish(host, credentials["mqtt"], marker)
    elif mode == "verify":
        assert_dashboard(host, credentials)
    elif mode != "read":
        raise ValueError("Unknown EMQX probe action")
    for password in (None, "deliberately-invalid"):
        with mqtt(host, password, allowed=False):
            pass
    subscribe(host, credentials["mqtt"], marker)
    print(
        f"PASS {mode} verified authenticated retained MQTT and denied missing/wrong credentials"
    )


if __name__ == "__main__":
    main()
