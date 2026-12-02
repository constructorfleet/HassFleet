"""Public catalog and repository snapshot behavior."""

import json
import os
import tempfile
import unittest
from pathlib import Path

import yaml

from hassfleet.catalog import Catalog, CatalogError, Repository, fetch_repository

MANIFEST = {
    "slug": "echo",
    "name": "Echo test app",
    "version": "1.2.3",
    "description": "Replies with the request body",
    "arch": ["aarch64", "amd64"],
    "image": "ghcr.io/example/{arch}-echo",
    "options": {"greeting": "hello"},
    "schema": {"greeting": "str"},
}


class CatalogTest(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(scratch) / "snapshot"
        self.root.mkdir()
        self.repo = Repository(
            "core", "https://github.com/example/apps", "a" * 40, self.root
        )

    def write_app(self, path="echo/config.yaml", **fields):
        manifest = self.root / path
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(yaml.safe_dump(MANIFEST | fields), encoding="utf-8")
        return manifest

    def test_loads_a_qualified_release_from_a_local_snapshot(self):
        self.write_app()

        catalog = Catalog([self.repo])
        (release,) = catalog.releases()

        self.assertEqual(release.slug, "core_echo")
        self.assertEqual(release.repository, "core")
        self.assertEqual(release.image, "ghcr.io/example/{arch}-echo")
        self.assertEqual(release.arch, ("aarch64", "amd64"))
        self.assertEqual(release.version, "1.2.3")
        self.assertEqual(release.name, "Echo test app")
        self.assertEqual(release.description, "Replies with the request body")
        self.assertEqual(release.options, {"greeting": "hello"})
        self.assertEqual(release.schema, {"greeting": "str"})
        self.assertEqual(catalog.get("core_echo"), release)
        self.assertIsNone(catalog.get("echo"))

    def test_failed_refresh_preserves_previous_releases(self):
        manifest = self.write_app()
        catalog = Catalog([self.repo])
        original = catalog.get("core_echo")
        self.assertEqual(catalog.repositories, (self.repo,))

        manifest.write_text("slug: echo\n", encoding="utf-8")
        with self.assertRaisesRegex(CatalogError, r"core.*echo/config.yaml.*name"):
            catalog.refresh()

        self.assertEqual(catalog.get("core_echo"), original)

    def test_json_and_nested_yaml_use_deterministic_manifest_order(self):
        self.write_app("z/app/config.yml", slug="last", version=1.0, schema=False)
        first = self.write_app("a/config.json", slug="first")
        first.write_text(json.dumps(MANIFEST | {"slug": "first"}), encoding="utf-8")
        self.write_app("a/rootfs/ignored/config.yaml", slug="inside_rootfs")
        self.write_app(".git/ignored/config.yaml", slug="inside_git")

        catalog = Catalog(repo for repo in (self.repo,))

        self.assertEqual(
            [(release.slug, release.version) for release in catalog.releases()],
            [("core_first", "1.2.3"), ("core_last", "1.0")],
        )
        self.assertIs(catalog.get("core_last").schema, False)

    def test_refresh_replaces_changed_and_deleted_releases(self):
        self.write_app()
        removed = self.write_app("removed/config.yaml", slug="removed")
        catalog = Catalog([self.repo])

        self.write_app(version="1.3.0", options={"greeting": "updated"})
        removed.unlink()
        catalog.refresh()

        self.assertEqual(catalog.get("core_echo").version, "1.3.0")
        self.assertIsNone(catalog.get("core_removed"))

    def test_releases_are_defensive_copies(self):
        self.write_app(options={"guest": {"name": "original"}})
        catalog = Catalog([self.repo])
        release = catalog.get("core_echo")

        release.options["guest"]["name"] = "caller mutation"
        catalog.releases()[0].schema["greeting"] = "caller mutation"

        self.assertEqual(
            catalog.get("core_echo").options, {"guest": {"name": "original"}}
        )
        self.assertEqual(catalog.get("core_echo").schema, {"greeting": "str"})

    def test_unsafe_and_unrecognized_capabilities_stay_visible_but_unsupported(self):
        self.write_app(
            apparmor=False,
            devices=["/dev/ttyUSB0"],
            docker_api=True,
            host_network=True,
            host_pid=False,
            privileged=["SYS_ADMIN"],
            vendor_host_mount=["/"],
        )

        self.assertEqual(
            Catalog([self.repo]).get("core_echo").unsupported,
            (
                "apparmor",
                "devices",
                "docker_api",
                "host_network",
                "privileged",
                "vendor_host_mount",
            ),
        )

    def test_a_device_option_remains_unsupported_without_an_explicit_device_list(self):
        self.write_app(schema={"hardware": [{"serial": "device(subsystem=tty)?"}]})

        self.assertEqual(
            Catalog([self.repo]).get("core_echo").unsupported, ("devices",)
        )

    def test_source_build_is_visible_but_unsupported(self):
        manifest = self.write_app()
        manifest.write_text(
            yaml.safe_dump(
                {key: value for key, value in MANIFEST.items() if key != "image"}
            ),
            encoding="utf-8",
        )

        release = Catalog([self.repo]).get("core_echo")

        self.assertEqual(release.image, "")
        self.assertEqual(release.unsupported, ("source_build",))

    def test_rejects_duplicate_qualified_slugs_in_a_snapshot(self):
        self.write_app()
        self.write_app("second/config.yaml")
        with self.assertRaisesRegex(
            CatalogError, r"duplicate qualified slug.*core_echo"
        ):
            Catalog([self.repo])

    def test_rejects_symlinked_manifests_and_ignores_symlinked_directories(self):
        external = self.root.parent / "external"
        external.mkdir()
        outside_manifest = external / "config.yaml"
        outside_manifest.write_text(yaml.safe_dump(MANIFEST), encoding="utf-8")
        (self.root / "borrowed").symlink_to(external, target_is_directory=True)
        self.assertEqual(Catalog([self.repo]).releases(), ())

        (self.root / "config.yaml").symlink_to(outside_manifest)
        with self.assertRaisesRegex(CatalogError, r"config.yaml.*regular file"):
            Catalog([self.repo])

    def test_rejects_nonregular_manifest_without_blocking(self):
        os.mkfifo(self.root / "config.yaml")
        with self.assertRaisesRegex(CatalogError, r"config.yaml.*regular file"):
            Catalog([self.repo])

    def test_invalid_documents_do_not_publish_any_release(self):
        manifest = self.write_app()
        cases = (
            (b"name: !!python/object:secret {}\n", "invalid YAML"),
            (b"name: first\nname: duplicate\n", "duplicate key"),
            (b"schema: &loop {x: *loop}\n", "aliases"),
            (b"schema: " + b"[" * 80 + b"str" + b"]" * 80, "nested"),
            (b"\x00\xff", "UTF-8"),
            (b"x" * 300_000, "size limit"),
        )
        for encoded, reason in cases:
            with self.subTest(reason=reason):
                manifest.write_bytes(encoded)
                with self.assertRaisesRegex(CatalogError, reason):
                    Catalog([self.repo])

    def test_rejects_schema_and_image_inputs_before_publication(self):
        cases = (
            ({"schema": True}, "schema"),
            ({"schema": {"greeting": "command(execute)"}}, "schema"),
            ({"schema": {"aliases": ["str", "int"]}}, "schema"),
            ({"options": ["wrong top-level options"]}, "options"),
            ({"slug": "../escape"}, "slug"),
            ({"image": "ghcr.io/org/app:latest"}, "image"),
            ({"arch": ["s390x"]}, "arch"),
        )
        for fields, field_name in cases:
            with self.subTest(field=fields):
                self.write_app(**fields)
                with self.assertRaisesRegex(CatalogError, field_name):
                    Catalog([self.repo])

    def test_rejects_unpinned_or_unsafe_repository_configuration(self):
        for address, revision, field in (
            ("https://github.com/example/apps", "main", "revision"),
            ("file:///tmp/repo", "a" * 40, "URL"),
            ("https://user:secret@github.com/example/apps", "a" * 40, "URL"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(CatalogError, field):
                Catalog([Repository("core", address, revision, self.root)])

    def test_schema_keeps_a_folded_choice_descriptor_from_an_upstream_manifest(self):
        self.write_app(schema={"voice": "list(alto|bass)\n"})

        release = Catalog([self.repo]).get("core_echo")

        self.assertEqual(release.schema, {"voice": "list(alto|bass)\n"})

    def test_folded_app_url_from_an_upstream_manifest_is_normalized(self):
        manifest = self.write_app()
        manifest.write_text(
            manifest.read_text(encoding="utf-8")
            + "url: >\n  https://example.test/app/docs\n",
            encoding="utf-8",
        )

        self.assertEqual(
            Catalog([self.repo]).get("core_echo").url, "https://example.test/app/docs"
        )

    def test_yaml_numeric_version_retains_the_exact_release_tag(self):
        manifest = self.write_app()
        text = manifest.read_text(encoding="utf-8")
        manifest.write_text(
            text.replace("version: 1.2.3", "version: 1.10"), encoding="utf-8"
        )

        self.assertEqual(Catalog([self.repo]).get("core_echo").version, "1.10")

    def test_fetch_rejects_unsafe_transport_and_existing_destinations(self):
        manifest = self.write_app()
        unsafe = Repository("core", "file:///opt/repo", "a" * 40, self.root)
        with self.assertRaisesRegex(CatalogError, "URL"):
            fetch_repository(unsafe)
        with self.assertRaisesRegex(CatalogError, "already exists"):
            fetch_repository(self.repo)
        self.assertTrue(manifest.is_file())


if __name__ == "__main__":
    unittest.main()
