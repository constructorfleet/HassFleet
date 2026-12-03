import tempfile
import unittest
from dataclasses import dataclass, field, replace
from pathlib import Path
from unittest.mock import patch

from hassfleet.controller import Controller

SLUG = "local_hello"
IMAGE = "docker.io/example/hello"
OLD = IMAGE + "@sha256:" + "1" * 64
NEW = IMAGE + "@sha256:" + "2" * 64


@dataclass(frozen=True)
class Release:
    slug: str = SLUG
    name: str = "Hello"
    version: str = "1.0.0"
    description: str = "Lab workload"
    image: str = IMAGE
    repository: str = "local"
    arch: tuple = ("amd64",)
    options: dict = field(default_factory=dict)
    schema: dict = field(default_factory=dict)
    url: str = ""
    unsupported: tuple = ()


class Catalog:
    repositories = ()

    def __init__(self, release=Release()):
        self.release = release

    def releases(self):
        return (self.release,)

    def get(self, slug):
        return self.release if slug == self.release.slug else None


class Runtime:
    def __init__(self):
        self.services = {}
        self.changes = []
        self.environment = {}
        self.fail_after_apply = False

    def observe(self, slug):
        service = self.services.get(slug)
        if service:
            return {
                "image": service[0],
                "state": "started" if service[1] else "stopped",
            }
        return None

    def apply(self, slug, *, image, running, generation, environment=()):
        self.environment[slug] = environment
        spec = (image, running, generation)
        if self.services.get(slug) != spec:
            self.changes.append((slug, spec))
        self.services[slug] = spec
        if self.fail_after_apply:
            self.fail_after_apply = False
            raise RuntimeError("manager became unavailable")

    def remove(self, slug):
        if self.services[slug][1]:
            raise RuntimeError("task may still be running")
        del self.services[slug]

    def logs(self, slug, lines):
        return f"{slug}: {lines}"


class ControllerTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "state.sqlite"
        self.catalog = Catalog()
        self.runtime = Runtime()
        self.admissions = {SLUG: {"1.0.0": OLD, "1.1.0": NEW}}

    def open(self, admissions=None, **kwargs):
        return Controller(
            self.catalog,
            self.runtime,
            self.path,
            arch="amd64",
            admissions=self.admissions if admissions is None else admissions,
            **kwargs,
        )

    def test_catalog_admission_and_stopped_install(self):
        with self.open({}) as controller:
            self.assertTrue(controller.catalog()[0].unsupported)
            with self.assertRaises(ValueError):
                controller.install(SLUG)
        self.assertEqual(self.runtime.changes, [])
        with self.open() as controller:
            self.assertFalse(controller.catalog()[0].unsupported)
            self.assertEqual(controller.install(SLUG)["state"], "stopped")
            self.assertEqual(controller.install(SLUG)["state"], "stopped")
            self.assertEqual(len(self.runtime.changes), 1)

    def test_lifecycle_updates_only_the_admitted_release(self):
        with self.open() as controller:
            controller.install(SLUG)
            self.assertEqual(controller.start(SLUG)["state"], "started")
            controller.start(SLUG)
            controller.restart(SLUG)
            self.assertEqual(self.runtime.services[SLUG], (OLD, True, 2))
            self.catalog.release = replace(self.catalog.release, version="1.1.0")
            self.assertTrue(controller.info(SLUG)["update_available"])
            self.assertEqual(controller.update(SLUG)["version"], "1.1.0")
            self.assertEqual(self.runtime.services[SLUG], (NEW, True, 3))
            self.assertEqual(controller.logs(SLUG, 9), "local_hello: 9")
            self.assertEqual(controller.stop(SLUG)["state"], "stopped")
            controller.remove(SLUG)
            self.assertEqual(controller.installed(), [])
            controller.remove(SLUG)
        self.assertEqual(self.runtime.changes[-1][1], (NEW, False, 3))

    def test_interrupted_request_recovers_without_a_second_restart(self):
        with self.open() as controller:
            controller.install(SLUG)
            controller.start(SLUG)
            self.runtime.fail_after_apply = True
            with self.assertRaises(RuntimeError):
                controller.restart(SLUG)
            self.assertTrue(controller.info(SLUG)["last_error"])
        changes = len(self.runtime.changes)
        with self.open() as controller:
            self.assertEqual(controller.reconcile(), {})
            self.assertEqual(controller.info(SLUG)["state"], "started")
            self.assertFalse(controller.info(SLUG).get("last_error"))
        self.assertEqual(len(self.runtime.changes), changes)

    def test_unapplied_update_does_not_report_the_old_task_as_started(self):
        with self.open() as controller:
            controller.install(SLUG)
            controller.start(SLUG)
            self.catalog.release = replace(self.catalog.release, version="1.1.0")
            with (
                patch.object(self.runtime, "apply", side_effect=RuntimeError),
                self.assertRaises(RuntimeError),
            ):
                controller.update(SLUG)
            info = controller.info(SLUG)
            self.assertEqual(info["desired_state"], "started")
            self.assertEqual(info["state"], "unknown")
            self.assertEqual(info["observed_image"], OLD)
            self.assertEqual(controller.reconcile(), {})
            self.assertEqual(controller.info(SLUG)["state"], "started")

    def test_revoked_admission_quiesces_existing_service(self):
        with self.open() as controller:
            controller.install(SLUG)
            controller.start(SLUG)
        with self.open({}) as controller:
            self.assertEqual(controller.reconcile(), {})
            self.assertEqual(controller.info(SLUG)["state"], "stopped")
            with self.assertRaises(ValueError):
                controller.start(SLUG)
        self.assertFalse(self.runtime.services[SLUG][1])

    def test_wrong_image_or_app_runtime_configuration_is_never_applied(self):
        self.catalog.release = replace(self.catalog.release, options={"sample": True})
        with self.open() as controller, self.assertRaises(ValueError):
            controller.install(SLUG)
        self.catalog.release = replace(self.catalog.release, options={})
        with (
            self.open(
                {SLUG: {"1.0.0": "ghcr.io/example/hello@sha256:" + "1" * 64}}
            ) as controller,
            self.assertRaises(ValueError),
        ):
            controller.install(SLUG)
        self.assertEqual(self.runtime.changes, [])

    def test_second_controller_cannot_acquire_the_same_state(self):
        with self.open(), self.assertRaisesRegex(RuntimeError, "already"):
            self.open()

    def test_opt_in_configuration_is_persisted_and_replayed(self):
        from hassfleet.emqx import EMQX_SLUG

        self.catalog.release = replace(
            self.catalog.release,
            slug=EMQX_SLUG,
            options={"env_vars": []},
            schema={"env_vars": [{"name": "str", "value": "str"}]},
            unsupported=("host_network", "ingress", "map"),
        )
        self.admissions = {EMQX_SLUG: {"1.0.0": OLD}}
        with self.open() as controller:
            self.assertTrue(controller.catalog()[0].unsupported)

        options = {
            "env_vars": [{"name": "EMQX_LOG__CONSOLE__LEVEL", "value": "warning"}]
        }
        with patch("hassfleet.controller.permits_release", return_value=True):
            with self.open(emqx_lab=True) as controller:
                controller.install(EMQX_SLUG)
                controller.start(EMQX_SLUG)
                controller.configure(EMQX_SLUG, options)
                self.assertFalse(controller.info(EMQX_SLUG)["ingress_panel"])
                controller.set_ingress_panel(EMQX_SLUG, True)
                self.assertEqual(controller.info(EMQX_SLUG)["options"], options)
                with self.assertRaises(ValueError):
                    controller.configure(EMQX_SLUG, {"env_vars": [{"name": "SECRET"}]})
            with self.open(emqx_lab=True) as controller:
                self.assertEqual(controller.reconcile(), {})
                self.assertTrue(controller.info(EMQX_SLUG)["ingress_panel"])
                self.assertEqual(
                    self.runtime.environment[EMQX_SLUG],
                    ("EMQX_LOG__CONSOLE__LEVEL=warning",),
                )
                self.assertEqual(self.runtime.services[EMQX_SLUG], (OLD, True, 2))


if __name__ == "__main__":
    unittest.main()
