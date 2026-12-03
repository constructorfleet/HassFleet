"""Durable desired state for the admitted Phase 1 app profile."""

from __future__ import annotations

import fcntl
import json
import os
import re
import sqlite3
from dataclasses import asdict, replace
from pathlib import Path
from threading import RLock

from .emqx import EMQX_SLUG, normalize_options, option_environment, permits_release

_PIN = re.compile(
    r"[a-z0-9][a-z0-9.-]*(?::[0-9]+)?/[a-z0-9][a-z0-9._/-]*@sha256:[a-f0-9]{64}"
)


def _image_name(reference: str) -> str:
    prefix, _, final = reference.split("@", 1)[0].rpartition("/")
    basename = final.split(":", 1)[0]
    return f"{prefix}/{basename}" if prefix else basename


class Controller:
    """Apply one durable app intent at a time using the configured runtime."""

    def __init__(
        self,
        catalog,
        runtime,
        state_path: Path,
        *,
        arch: str,
        admissions: dict,
        emqx_lab=False,
    ):
        if arch not in {"amd64", "aarch64"}:
            raise ValueError("Phase 1 supports amd64 and aarch64")
        if not isinstance(admissions, dict) or any(
            not isinstance(slug, str)
            or not isinstance(pins, dict)
            or any(
                not isinstance(v, str)
                or not isinstance(ref, str)
                or not _PIN.fullmatch(ref)
                for v, ref in pins.items()
            )
            for slug, pins in admissions.items()
        ):
            raise ValueError(
                "Every admitted release must declare an immutable image digest"
            )
        self._catalog = catalog
        self._runtime = runtime
        self._arch = arch
        self._emqx_lab = emqx_lab
        self._admissions = {slug: dict(pins) for slug, pins in admissions.items()}
        self._lock = RLock()
        self._owner = os.open(
            Path(f"{state_path}.lock"), os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600
        )
        db = None
        try:
            try:
                fcntl.flock(self._owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("A controller already owns this state") from exc
            descriptor = os.open(
                state_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
            )
            os.close(descriptor)
            db = sqlite3.connect(state_path, check_same_thread=False)
            with db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS apps (slug TEXT PRIMARY KEY, spec TEXT NOT NULL)"
                )
            self._db = db
        except BaseException:
            if db is not None:
                db.close()
            os.close(self._owner)
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        with self._lock:
            if self._owner is not None:
                self._db.close()
                os.close(self._owner)
                self._owner = None

    def _eligibility(self, release):
        image = self._admissions.get(release.slug, {}).get(release.version)
        reasons = list(release.unsupported)
        if release.slug == EMQX_SLUG:
            if self._emqx_lab and permits_release(release, image, self._arch):
                return image, ()
            reasons.append("EMQX requires the reviewed lab manifest and image")
        if self._arch not in release.arch:
            reasons.append("Release does not support the selected architecture")
        if release.options or release.schema:
            reasons.append(
                "App runtime options are outside the admitted Phase 1 profile"
            )
        expected = release.image.replace("{arch}", self._arch)
        if not image or not expected or _image_name(image) != _image_name(expected):
            reasons.append("No approved digest for this release and image")
        return image, tuple(reasons)

    def catalog(self):
        return tuple(
            replace(release, unsupported=self._eligibility(release)[1])
            for release in self._catalog.releases()
        )

    def repositories(self):
        return self._catalog.repositories

    def capabilities(self):
        return {
            "runtime": "swarm",
            "placement": "single-configured-node",
            "image_admission": "explicit-digest-per-release",
            "repository_source": "operator-configured-snapshots",
            "app_options": self._emqx_lab,
            "app_ingress": False,
            "automatic_failover": False,
            "live_logs": False,
        }

    def _load(self, slug):
        row = self._db.execute(
            "SELECT spec FROM apps WHERE slug = ?", (slug,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def _require(self, slug):
        if (record := self._load(slug)) is None:
            raise KeyError(slug)
        return record

    def _store(self, record):
        with self._db:
            self._db.execute(
                "INSERT INTO apps VALUES (?, ?) ON CONFLICT(slug) DO UPDATE SET spec=excluded.spec",
                (record["release"]["slug"], json.dumps(record)),
            )

    def _admitted(self, record):
        release = record["release"]
        if release["slug"] == EMQX_SLUG:
            current = self._catalog.get(EMQX_SLUG)
            if (
                not self._emqx_lab
                or current is None
                or not permits_release(current, record["image"], self._arch)
            ):
                return False
        return (
            self._admissions.get(release["slug"], {}).get(release["version"])
            == record["image"]
        )

    def _apply(self, record):
        slug = record["release"]["slug"]
        try:
            target = record["target"]
            runtime_options = {}
            if slug == EMQX_SLUG and "runtime_options" in record:
                runtime_options["environment"] = option_environment(
                    record["runtime_options"]
                )
            if target == "removed" or not self._admitted(record):
                if self._runtime.observe(slug) is not None:
                    self._runtime.apply(
                        slug,
                        image=record["image"],
                        running=False,
                        generation=record["generation"],
                        **runtime_options,
                    )
                    if target == "removed":
                        self._runtime.remove(slug)
                if target == "removed":
                    with self._db:
                        self._db.execute("DELETE FROM apps WHERE slug = ?", (slug,))
                    return
            else:
                self._runtime.apply(
                    slug,
                    image=record["image"],
                    running=target == "started",
                    generation=record["generation"],
                    **runtime_options,
                )
        except RuntimeError:
            message = "Swarm has not confirmed this app's desired state"
            if record.get("last_error") != message:
                record["last_error"] = message
                self._store(record)
            raise
        if record.get("last_error"):
            record["last_error"] = None
            self._store(record)

    def reconcile(self):
        errors = {}
        with self._lock:
            slugs = self._db.execute("SELECT slug FROM apps ORDER BY slug").fetchall()
        for (slug,) in slugs:
            with self._lock:
                record = self._load(slug)
                if record:
                    try:
                        self._apply(record)
                    except RuntimeError:
                        errors[slug] = record["last_error"]
        return errors

    def _view(self, record):
        release = record["release"]
        slug = release["slug"]
        latest = self._catalog.get(slug)
        next_image, blocked = (
            self._eligibility(latest) if latest else (None, ("Unavailable",))
        )
        try:
            observed = self._runtime.observe(slug)
        except RuntimeError:
            observed = None
        observed_image = observed["image"] if observed else None
        state = (
            observed["state"]
            if observed and observed_image == record["image"]
            else "unknown"
        )
        admitted = self._admitted(record)
        return {
            **release,
            "options": record.get("runtime_options", release["options"]),
            "emqx_lab": slug == EMQX_SLUG and admitted,
            "ingress_panel": admitted
            and record["target"] != "removed"
            and record.get("ingress_panel", False),
            "image": record["image"],
            "observed_image": observed_image,
            "state": state,
            "desired_state": record["target"] if admitted else "stopped",
            "version_latest": latest.version if latest else release["version"],
            "update_available": bool(
                latest
                and not blocked
                and (
                    latest.version != release["version"]
                    or next_image != record["image"]
                )
            ),
            "last_error": record.get("last_error"),
        }

    def installed(self):
        with self._lock:
            records = self._db.execute("SELECT spec FROM apps ORDER BY slug").fetchall()
            return [self._view(json.loads(spec)) for (spec,) in records]

    def info(self, slug):
        with self._lock:
            return self._view(self._require(slug))

    def _select(self, slug):
        release = self._catalog.get(slug)
        if release is None:
            raise KeyError(slug)
        image, reasons = self._eligibility(release)
        if reasons:
            raise ValueError(". ".join(reasons))
        return asdict(release), image

    def install(self, slug):
        with self._lock:
            record = self._load(slug)
            if record is None:
                release, image = self._select(slug)
                record = {
                    "release": release,
                    "image": image,
                    "target": "stopped",
                    "generation": 1,
                }
                if slug == EMQX_SLUG:
                    record["runtime_options"] = normalize_options(release["options"])
                self._store(record)
            if record["target"] == "removed":
                raise ValueError("Uninstall is still pending")
            self._apply(record)
            return self._view(record)

    def _validated_options(self, record, options):
        if record["release"]["slug"] == EMQX_SLUG and self._admitted(record):
            if options == {}:
                options = {"env_vars": []}
            return normalize_options(options)
        if not isinstance(options, dict) or options:
            raise ValueError("This app profile does not deliver runtime options")
        return {}

    def validate_options(self, slug, options):
        with self._lock:
            try:
                self._validated_options(self._require(slug), options)
            except ValueError:
                return False
            return True

    def configure(self, slug, options):
        with self._lock:
            record = self._require(slug)
            if record["target"] == "removed":
                raise ValueError("Uninstall is still pending")
            updated = self._validated_options(record, options)
            if slug == EMQX_SLUG and updated != record.get("runtime_options"):
                if not self._admitted(record):
                    raise ValueError("The installed image has no current admission")
                record["runtime_options"] = updated
                record["generation"] += 1
                self._store(record)
                self._apply(record)
            return self._view(record)

    def set_ingress_panel(self, slug, enabled):
        with self._lock:
            record = self._require(slug)
            if (
                type(enabled) is not bool
                or slug != EMQX_SLUG
                or not self._admitted(record)
                or record["target"] == "removed"
            ):
                raise ValueError("Sidebar preference requires an admitted EMQX app")
            if record.get("ingress_panel", False) != enabled:
                record["ingress_panel"] = enabled
                self._store(record)

    def _change(self, slug, target, *, restart=False):
        with self._lock:
            record = self._require(slug)
            if record["target"] == "removed":
                raise ValueError("Uninstall is still pending")
            if target == "started" and not self._admitted(record):
                raise ValueError("The installed image has no current admission")
            if restart:
                record["generation"] += 1
            record["target"] = target
            self._store(record)
            self._apply(record)
            return self._view(record)

    def start(self, slug):
        return self._change(slug, "started")

    def stop(self, slug):
        return self._change(slug, "stopped")

    def restart(self, slug):
        return self._change(slug, "started", restart=True)

    def update(self, slug):
        with self._lock:
            record = self._require(slug)
            if record["target"] == "removed":
                raise ValueError("Uninstall is still pending")
            release, image = self._select(slug)
            if (
                image != record["image"]
                or release["version"] != record["release"]["version"]
            ):
                record["image"] = image
                record["release"] = release
                record["generation"] += 1
                self._store(record)
            self._apply(record)
            return self._view(record)

    def remove(self, slug):
        with self._lock:
            if record := self._load(slug):
                record["target"] = "removed"
                self._store(record)
                self._apply(record)

    def logs(self, slug, lines=100):
        if type(lines) is not int or not 1 <= lines <= 1000:
            raise ValueError("Log lines must be an integer in 1..1000")
        with self._lock:
            self._require(slug)
            return self._runtime.logs(slug, lines)
