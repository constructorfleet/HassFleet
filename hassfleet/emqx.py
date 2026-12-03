"""Admission for the reviewed Home Assistant Community EMQX lab image."""

from .catalog import Release

EMQX_SLUG = "a0d7b954_emqx"
EMQX_VERSION = "0.10.1"
EMQX_MANIFEST_SHA256 = (
    "67bc43e2519cc7b04acc1bb3a22b013ec2561f38c8f7474076f211117bb5b9be"
)

_IMAGE_REPOSITORY = "ghcr.io/hassio-addons/emqx"
EMQX_IMAGE = (
    _IMAGE_REPOSITORY
    + "@sha256:de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d"
)
_PLATFORM_DIGESTS = {
    "amd64": "sha256:605401c62ea02e7b26c1e65407d952266fdab18c145e2cb7f8fcadc36d088809",
    "aarch64": "sha256:4e991dc64e70ae8480e0a569caaa1b94a856548a58423a065080d5186827a075",
}
_MANIFEST_OPTIONS = {"env_vars": []}
_MANIFEST_SCHEMA = {
    "env_vars": [{"name": "match(^EMQX_([A-Z0-9_])+$)", "value": "str"}]
}
_MANIFEST_CAPABILITIES = (
    "host_network",
    "ingress",
    "ingress_port",
    "ingress_stream",
    "map",
    "startup",
)


def permits_release(release: Release, image: str | None, arch: str) -> bool:
    """Match the reviewed manifest and selected platform without granting policy approval."""
    platform_digest = _PLATFORM_DIGESTS.get(arch)
    return (
        platform_digest is not None
        and image in {EMQX_IMAGE, f"{_IMAGE_REPOSITORY}@{platform_digest}"}
        and release.slug == EMQX_SLUG
        and release.version == EMQX_VERSION
        and release.repository == "a0d7b954"
        and release.image == _IMAGE_REPOSITORY
        and release.arch == ("aarch64", "amd64")
        and release.manifest_sha256 == EMQX_MANIFEST_SHA256
        and release.options == _MANIFEST_OPTIONS
        and release.schema == _MANIFEST_SCHEMA
        and release.unsupported == _MANIFEST_CAPABILITIES
    )


_CONSOLE_LEVEL = "EMQX_LOG__CONSOLE__LEVEL"
_LOG_LEVELS = frozenset(
    {"info", "notice", "warning", "error", "critical", "alert", "emergency"}
)


class EmqxOptionsError(ValueError):
    """An options request does not fit the admitted lab profile."""


def normalize_options(options: object) -> dict[str, list[dict[str, str]]]:
    """Validate a fresh, canonical Bashio options object for this profile.

    The pinned startup script logs each name and value supplied by Bashio.
    Consequently options may contain only the enumerated nonsecret setting.
    """
    if not isinstance(options, dict) or not options.keys() <= {"env_vars"}:
        raise EmqxOptionsError("EMQX options must be an object with optional env_vars")

    entries = options.get("env_vars", [])
    if not isinstance(entries, list):
        raise EmqxOptionsError("EMQX env_vars must be an array")
    if len(entries) > 1:
        raise EmqxOptionsError("EMQX admits at most one environment option")
    if not entries:
        return {"env_vars": []}

    (entry,) = entries
    if not isinstance(entry, dict) or entry.keys() != {"name", "value"}:
        raise EmqxOptionsError("Each EMQX environment option needs a name and value")
    if entry["name"] != _CONSOLE_LEVEL:
        raise EmqxOptionsError(
            "EMQX environment option is outside the admitted profile"
        )
    level = entry["value"]
    if not isinstance(level, str) or len(level) > 9 or level not in _LOG_LEVELS:
        raise EmqxOptionsError("EMQX console log level is outside the admitted profile")
    return {"env_vars": [{"name": _CONSOLE_LEVEL, "value": level}]}


def option_environment(options: object) -> tuple[str, ...]:
    """Translate admitted options to immutable Docker environment assignments."""
    return tuple(
        f"{entry['name']}={entry['value']}"
        for entry in normalize_options(options)["env_vars"]
    )
