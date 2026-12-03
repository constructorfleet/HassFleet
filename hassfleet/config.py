"""Operator-owned configuration and Core credential loading."""

import ipaddress
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path


def _object(value, required, optional=()):
    if not isinstance(value, dict):
        raise TypeError("Expected a configuration object")
    missing = set(required).difference(value)
    unknown = set(value).difference(required, optional)
    if missing or unknown:
        raise ValueError(
            f"Configuration fields missing {sorted(missing)} or unknown {sorted(unknown)}"
        )
    return dict(value)


def _no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate configuration key {key}")
        obj[key] = value
    return obj


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a nonempty string in configuration")
    return value


@dataclass(frozen=True)
class Config:
    state: Path
    core_token_file: Path
    arch: str
    host: str
    port: int
    repositories: tuple[dict, ...]
    admissions: dict
    swarm: dict
    core_version: str
    emqx_lab: bool = False
    emqx_token_file: Path | None = None

    def token(self):
        return _read_token(self.core_token_file)

    def emqx_token(self):
        if self.emqx_token_file is None:
            return None
        token = _read_token(self.emqx_token_file)
        if token == self.token():
            raise ValueError("EMQX and Core require different tokens")
        return token


def _read_token(path):
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    ) as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise ValueError("Token file must be a regular owner-only file")
        value = handle.read(4097).strip()
    if (
        len(value) < 32
        or len(value) > 1024
        or not value.isascii()
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        raise ValueError(
            "Token file must contain one ASCII token of 32 to 1024 characters"
        )
    return value


def load_config(path: Path) -> Config:
    """Read a finite, explicit Phase 1 configuration."""
    with path.open(encoding="utf-8") as handle:
        body = handle.read(262145)
    if len(body) > 262144:
        raise ValueError("Configuration exceeds 256 KiB")
    data = _object(
        json.loads(body, object_pairs_hook=_no_duplicates),
        (
            "state",
            "core_token_file",
            "arch",
            "listen",
            "repositories",
            "admissions",
            "swarm",
        ),
        ("core_version", "emqx_lab", "emqx_token_file"),
    )
    listen = _object(data["listen"], ("host", "port"))
    ip = ipaddress.IPv4Address(_text(listen["host"]))
    if not ip.is_private or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
        raise ValueError(
            "Listen host must be loopback or a private unicast IPv4 address"
        )
    if type(listen["port"]) is not int or not 1 <= listen["port"] <= 65535:
        raise ValueError("Listen port must be in 1..65535")
    if not isinstance(data["repositories"], list):
        raise TypeError("Repositories must be an array")
    if not isinstance(data["admissions"], dict):
        raise TypeError("Admissions must be an object")
    emqx_lab = data.get("emqx_lab", False)
    if type(emqx_lab) is not bool:
        raise TypeError("emqx_lab must be a boolean")
    parent = path.absolute().parent
    token_path = data.get("emqx_token_file")
    if emqx_lab and token_path is None:
        raise ValueError("The EMQX lab requires a distinct emqx_token_file")
    repositories = []
    for raw in data["repositories"]:
        repo = _object(raw, ("id", "url", "revision", "root"), ("name",))
        repo = {key: _text(value) for key, value in repo.items()}
        repo["root"] = parent / repo["root"]
        repositories.append(repo)
    swarm = _object(
        data["swarm"],
        ("socket_path", "cluster_id", "node_id", "namespace", "network_id"),
    )
    swarm = {key: _text(value) for key, value in swarm.items()}
    return Config(
        state=parent / _text(data["state"]),
        core_token_file=parent / _text(data["core_token_file"]),
        arch=_text(data["arch"]),
        host=str(ip),
        port=listen["port"],
        repositories=tuple(repositories),
        admissions=data["admissions"],
        swarm=swarm,
        core_version=_text(data.get("core_version", "2026.11.3")),
        emqx_lab=emqx_lab,
        emqx_token_file=parent / _text(token_path) if token_path is not None else None,
    )
