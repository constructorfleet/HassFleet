"""Home Assistant app metadata from operator-selected repository snapshots."""

import errno
import json
import math
import os
import re
import stat
import subprocess
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any, ClassVar
from urllib.parse import urlsplit

import yaml


class CatalogError(ValueError):
    """A repository snapshot or its manifests could not be admitted."""


@dataclass(frozen=True)
class Repository:
    id: str
    url: str
    revision: str
    root: Path
    name: str = ""


@dataclass(frozen=True)
class Release:
    slug: str
    name: str
    version: str
    description: str
    repository: str
    image: str
    arch: tuple[str, ...]
    options: dict
    schema: Any
    url: str = ""
    unsupported: tuple[str, ...] = ()
    manifest_sha256: str = ""


_MANIFEST_NAMES = frozenset({"config.yaml", "config.yml", "config.json"})
_MAX_MANIFEST_SIZE = 256 * 1024
_MAX_DEPTH = 32
_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_COMMIT = re.compile(r"[a-f0-9]{40}")
_IMAGE_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
_IMAGE_COMPONENT = re.compile(r"[a-z0-9]+(?:(?:[.]|_{1,2}|-+)[a-z0-9]+)*")
_ARCHITECTURES = frozenset({"amd64", "aarch64", "armv7", "armhf", "i386"})
_SCHEMA_SCALAR = re.compile(
    r"(?:bool|email|url|port|device(?:\(subsystem=[a-z]+\))?"
    r"|(?:str|password)(?:\(\d*,\d*\))?"
    r"|int(?:\((?:-?\d+)?,(?:-?\d+)?\))?"
    r"|float(?:\((?:-?\d*\.?\d+)?,(?:-?\d*\.?\d+)?\))?"
    r"|match\(.*\)|list\(.+\))\??"
)
_METADATA_FIELDS = frozenset(
    {
        "arch",
        "advanced",
        "breaking_versions",
        "description",
        "image",
        "init",
        "name",
        "options",
        "panel_admin",
        "panel_icon",
        "panel_title",
        "schema",
        "slug",
        "stage",
        "url",
        "version",
    }
)
_BOOLEAN_CAPABILITIES = frozenset(
    {
        "audio",
        "auth_api",
        "auto_uart",
        "devicetree",
        "docker_api",
        "full_access",
        "gpio",
        "hassio_api",
        "homeassistant_api",
        "host_dbus",
        "host_ipc",
        "host_network",
        "host_pid",
        "host_uts",
        "ingress",
        "ingress_stream",
        "journald",
        "kernel_modules",
        "privileged_mode",
        "realtime",
        "stdin",
        "supervisor_api_tcp",
        "tmpfs",
        "uart",
        "udev",
        "usb",
        "video",
    }
)
_LIST_CAPABILITIES = frozenset(
    {"devices", "discovery", "map", "privileged", "services"}
)
_MAP_CAPABILITIES = frozenset({"environment", "ports", "ports_description", "ulimits"})


def _mapping(pairs: Iterable[tuple[Any, Any]]) -> dict:
    values: dict = {}
    for key, value in pairs:
        if not isinstance(key, str):
            raise CatalogError("mapping keys must be strings")
        if key in values:
            raise CatalogError("duplicate key in mapping")
        values[key] = value
    return values


class _ManifestLoader(yaml.SafeLoader):
    # Bare date-like strings can be valid Docker tags and option values.
    yaml_implicit_resolvers: ClassVar[dict] = {
        key: [
            (tag, pattern) for tag, pattern in rules if not tag.endswith(":timestamp")
        ]
        for key, rules in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    _depth = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise CatalogError("YAML aliases are unsupported")
        if self._depth >= _MAX_DEPTH:
            raise CatalogError("manifest is nested too deeply")

        self._depth += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1

    def get_single_data(self):
        root = self.get_single_node()
        if isinstance(root, yaml.MappingNode):
            for key, value in root.value:
                if (
                    key.value == "version"
                    and isinstance(value, yaml.ScalarNode)
                    and value.tag
                    in {"tag:yaml.org,2002:int", "tag:yaml.org,2002:float"}
                ):
                    # Docker tags are text. Preserve the spelling of bare YAML
                    # versions such as 1.10 rather than rounding them to 1.1.
                    value.tag = "tag:yaml.org,2002:str"
        return self.construct_document(root) if root is not None else None

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            raise CatalogError("invalid YAML mapping")
        return _mapping(
            (
                self.construct_object(key, deep=deep),
                self.construct_object(value, deep=deep),
            )
            for key, value in node.value
        )


def _validate_data(value: Any, depth: int = 0) -> None:
    if depth > _MAX_DEPTH:
        raise CatalogError("manifest is nested too deeply")
    if isinstance(value, dict):
        for item in value.values():
            _validate_data(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _validate_data(item, depth + 1)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise CatalogError("manifest contains a non-finite number")
    elif value is not None and not isinstance(value, (str, int, bool)):
        raise CatalogError("manifest values must be JSON compatible")


def _read_manifest(directory_fd: int, name: str) -> tuple[dict, str]:
    try:
        fd = os.open(
            name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd
        )
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise CatalogError(
                "manifest must be a regular file without symlinks"
            ) from None
        raise CatalogError(f"cannot open manifest: {exc.strerror}") from None

    with os.fdopen(fd, "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise CatalogError("manifest must be a regular file without symlinks")
        raw = file.read(_MAX_MANIFEST_SIZE + 1)
    if len(raw) > _MAX_MANIFEST_SIZE:
        raise CatalogError("manifest exceeds the 256 KiB size limit")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise CatalogError("manifest must be valid UTF-8") from None

    try:
        if name.endswith(".json"):
            manifest = json.loads(text, object_pairs_hook=_mapping)
        else:
            manifest = yaml.load(text, Loader=_ManifestLoader)
    except json.JSONDecodeError as exc:
        raise CatalogError(f"invalid JSON at line {exc.lineno}") from None
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        message = f"invalid YAML at line {mark.line + 1}" if mark else "invalid YAML"
        raise CatalogError(message) from None
    except RecursionError:
        raise CatalogError("manifest is nested too deeply") from None
    except CatalogError:
        raise
    except ValueError:
        raise CatalogError("manifest contains an invalid scalar") from None

    if not isinstance(manifest, dict):
        raise CatalogError("manifest must be a mapping")
    _validate_data(manifest)
    return manifest, sha256(raw).hexdigest()


def _parse_url(value: str):
    if not isinstance(value, str) or not value:
        raise CatalogError("URL must be a nonempty HTTP or HTTPS URL")
    if any(ord(char) <= 32 or ord(char) == 127 or char == "\\" for char in value):
        raise CatalogError("URL contains whitespace or unsafe characters")
    try:
        parsed = urlsplit(value)
        # Access port to reject malformed and out-of-range ports.
        _ = parsed.port
    except ValueError:
        raise CatalogError("invalid URL") from None
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise CatalogError(
            "URL must be HTTP or HTTPS with a host and without credentials"
        )
    return parsed


def _validate_repository(repository: Repository) -> None:
    if not isinstance(repository.id, str) or not _SLUG.fullmatch(repository.id):
        raise CatalogError("repository ID must be a slug")
    if not isinstance(repository.name, str):
        raise CatalogError(f"{repository.id}: repository name must be a string")
    if not isinstance(repository.revision, str) or not _COMMIT.fullmatch(
        repository.revision
    ):
        raise CatalogError(
            f"{repository.id}: revision must be a full 40-hex Git commit"
        )
    try:
        parsed = _parse_url(repository.url)
        if parsed.scheme != "https" or parsed.query or parsed.fragment:
            raise CatalogError(
                "repository URL must use HTTPS without a query or fragment"
            )
    except CatalogError as exc:
        raise CatalogError(f"{repository.id}: {exc}") from None


def _validate_image(image: str) -> None:
    if not isinstance(image, str) or not image or len(image) > 255:
        raise CatalogError("image must be an untagged OCI image name")
    components = image.replace("{arch}", "amd64").split("/")
    if len(components) > 1:
        registry = components[0]
        if "." in registry or ":" in registry or registry == "localhost":
            parsed = _parse_url(f"https://{registry}")
            if (
                parsed.path
                or parsed.query
                or parsed.fragment
                or not re.fullmatch(
                    r"[a-z0-9.:-]+|\[[a-f0-9:]+\](?::[0-9]+)?", registry
                )
            ):
                raise CatalogError("image has an invalid registry")
            components.pop(0)
    if not all(_IMAGE_COMPONENT.fullmatch(component) for component in components):
        raise CatalogError("image must be an untagged OCI image name")


def _validate_schema(node: Any) -> bool:
    """Validate all option descriptors and report whether any request hardware."""
    if isinstance(node, dict):
        device_requirements = [_validate_schema(value) for value in node.values()]
        return any(device_requirements)
    if isinstance(node, list):
        if len(node) != 1 or isinstance(node[0], list):
            raise CatalogError("schema lists require one element definition")
        return _validate_schema(node[0])
    if not isinstance(node, str) or not _SCHEMA_SCALAR.fullmatch(node.rstrip("\n")):
        raise CatalogError("schema contains an invalid option type")
    return node.startswith("device")


def _unsupported_capabilities(manifest: dict, requires_device: bool) -> tuple[str, ...]:
    unsupported = []
    for field, value in manifest.items():
        if field in _METADATA_FIELDS:
            continue
        if field in _BOOLEAN_CAPABILITIES or field == "apparmor":
            if not isinstance(value, bool):
                raise CatalogError(f"{field} must be a boolean")
            requested = not value if field == "apparmor" else value
            if not requested:
                continue
        elif field in _LIST_CAPABILITIES:
            if not isinstance(value, list):
                raise CatalogError(f"{field} must be a list")
            if not value:
                continue
        elif field in _MAP_CAPABILITIES:
            if not isinstance(value, dict):
                raise CatalogError(f"{field} must be a mapping")
            if not value:
                continue
        unsupported.append(field)
    if "image" not in manifest:
        unsupported.append("source_build")
    if requires_device:
        unsupported.append("devices")
    return tuple(sorted(set(unsupported)))


def _make_release(
    repository: Repository, manifest: dict, manifest_sha256: str
) -> Release:
    for field in ("name", "slug", "description"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise CatalogError(f"{field} must be a nonempty string")
    manifest_slug = manifest["slug"]
    if not _SLUG.fullmatch(manifest_slug):
        raise CatalogError("slug contains invalid characters")

    version = manifest.get("version")
    if not isinstance(version, str) or not _IMAGE_TAG.fullmatch(version):
        raise CatalogError("version must be a valid OCI tag")

    image = manifest.get("image", "")
    if "image" in manifest:
        _validate_image(image)

    arch = manifest.get("arch")
    if (
        not isinstance(arch, list)
        or not arch
        or not all(isinstance(item, str) and item in _ARCHITECTURES for item in arch)
    ):
        raise CatalogError("arch must list supported Home Assistant architectures")
    if len(set(arch)) != len(arch):
        raise CatalogError("arch contains a duplicate architecture")

    options = manifest.get("options", {})
    if not isinstance(options, dict):
        raise CatalogError("options must be a mapping")
    schema = manifest.get("schema", {})
    requires_device = False
    if schema is not False:
        if not isinstance(schema, dict):
            raise CatalogError("schema must be a mapping or false")
        requires_device = _validate_schema(schema)

    url = manifest.get("url", "")
    if isinstance(url, str):
        url = url.rstrip("\n")
    if "url" in manifest:
        try:
            _parse_url(url)
        except CatalogError as exc:
            raise CatalogError(f"app {exc}") from None

    return Release(
        slug=f"{repository.id}_{manifest_slug}",
        name=manifest["name"],
        version=version,
        description=manifest["description"],
        repository=repository.id,
        image=image,
        arch=tuple(arch),
        options=options,
        schema=schema,
        url=url,
        unsupported=_unsupported_capabilities(manifest, requires_device),
        manifest_sha256=manifest_sha256,
    )


def _raise_walk_error(error: OSError) -> None:
    raise error


def _read_repository(repository: Repository) -> dict[str, Release]:
    manifests: list[tuple[Path, Release]] = []
    try:
        root_fd = os.open(repository.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise CatalogError(
            f"{repository.id}: snapshot root must be a real directory"
        ) from None
    try:
        for directory, directories, files, fd in os.fwalk(
            ".", follow_symlinks=False, onerror=_raise_walk_error, dir_fd=root_fd
        ):
            names = _MANIFEST_NAMES.intersection(files + directories)
            path = Path(directory)
            directories[:] = sorted(
                name
                for name in directories
                if not name.startswith(".") and name != "rootfs"
            )
            if not names:
                continue
            if len(names) != 1:
                raise CatalogError(
                    f"{repository.id} {str(path)!r}: multiple app manifests"
                )
            (name,) = names
            try:
                manifest, fingerprint = _read_manifest(fd, name)
                release = _make_release(repository, manifest, fingerprint)
            except CatalogError as exc:
                raise CatalogError(
                    f"{repository.id} {str(path / name)!r}: {exc}"
                ) from None
            manifests.append((path / name, release))
    except OSError as exc:
        raise CatalogError(
            f"{repository.id}: cannot read snapshot: {exc.strerror}"
        ) from None

    releases = {}
    for path, release in sorted(manifests):
        if release.slug in releases:
            raise CatalogError(
                f"{repository.id} {str(path)!r}: duplicate qualified slug {release.slug!r}"
            )
        releases[release.slug] = release
    return releases


class Catalog:
    """One current release per qualified slug in the configured snapshots."""

    def __init__(self, repositories: Iterable[Repository]):
        self._repositories = tuple(repositories)
        self._refresh_lock = Lock()
        ids: set[str] = set()
        for repository in self.repositories:
            _validate_repository(repository)
            if repository.id in ids:
                raise CatalogError(f"duplicate repository ID {repository.id!r}")
            ids.add(repository.id)
        self.refresh()

    @property
    def repositories(self) -> tuple[Repository, ...]:
        return self._repositories

    def refresh(self) -> None:
        """Replace the catalog only after all configured snapshots validate."""
        with self._refresh_lock:
            releases: dict[str, Release] = {}
            for repository in self.repositories:
                for slug, release in _read_repository(repository).items():
                    if slug in releases:
                        raise CatalogError(f"duplicate qualified slug {slug!r}")
                    releases[slug] = release
            self._releases = releases

    def releases(self) -> tuple[Release, ...]:
        return deepcopy(tuple(self._releases.values()))

    def get(self, slug: str) -> Release | None:
        return deepcopy(self._releases.get(slug))


def _git(directory: Path, *args: str) -> str:
    # The checkout is new, and ambient Git configuration must not introduce
    # credential helpers, filters, URL rewrites, or custom transports.
    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https",
    }
    try:
        completed = subprocess.run(
            [
                "git",
                "-c",
                f"core.hooksPath={os.devnull}",
                "-c",
                "http.followRedirects=false",
                *args,
            ],
            cwd=directory,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            check=True,
            timeout=60,
        )
    except FileNotFoundError:
        raise CatalogError("Git executable is unavailable") from None
    except subprocess.TimeoutExpired:
        raise CatalogError(f"git {args[0]} timed out") from None
    except subprocess.CalledProcessError as exc:
        raise CatalogError(
            f"git {args[0]} failed with exit status {exc.returncode}"
        ) from None
    return completed.stdout.strip()


def fetch_repository(repository: Repository) -> Path:
    """Fetch and validate an HTTPS commit into a new, operator-selected root.

    The destination parent must exist. This operator action publishes a validated
    checkout atomically and refuses to replace an existing destination. Local
    catalog reads do not fetch or run Git.
    """
    _validate_repository(repository)
    root = repository.root
    if os.path.lexists(root):
        raise CatalogError(f"{repository.id}: snapshot destination already exists")
    try:
        with TemporaryDirectory(
            prefix=".hassfleet-fetch-", dir=root.parent
        ) as directory:
            checkout = Path(directory) / "snapshot"
            checkout.mkdir(mode=0o700)
            _git(checkout, "init", "--quiet", "--template=")
            _git(
                checkout,
                "fetch",
                "--quiet",
                "--depth=1",
                "--no-tags",
                "--no-recurse-submodules",
                "--",
                repository.url,
                repository.revision,
            )
            actual_revision = _git(
                checkout, "rev-parse", "--verify", "FETCH_HEAD^{commit}"
            )
            if actual_revision != repository.revision:
                raise CatalogError(
                    f"{repository.id}: fetched commit does not match its pin"
                )
            _git(checkout, "checkout", "--quiet", "--detach", actual_revision)
            _read_repository(replace(repository, root=checkout))
            if os.path.lexists(root):
                raise CatalogError(
                    f"{repository.id}: snapshot destination already exists"
                )
            # A concurrent fetch publishes a nonempty directory, which rename
            # cannot replace. Keep the checkout private until this operation.
            checkout.rename(root)
    except OSError as exc:
        raise CatalogError(
            f"{repository.id}: cannot publish snapshot: {exc.strerror}"
        ) from None
    return root
