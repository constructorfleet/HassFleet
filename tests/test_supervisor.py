from threading import get_ident
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase

from aiohttp.test_utils import TestClient, TestServer

from hassfleet.supervisor import create_app

TOKEN = "disposable-core-token"
APP = "pilot_demo"
BLOCKED = "pilot_restricted"


def release(slug, *, unsupported=(), arch=("amd64", "aarch64")):
    return SimpleNamespace(
        slug=slug,
        name=slug,
        version="2.0.0",
        description="A disposable fixture app",
        repository="pilot",
        image=f"example.invalid/{slug}@sha256:" + "a" * 64,
        arch=arch,
        options={},
        schema={},
        url="https://example.invalid/apps",
        unsupported=unsupported,
    )


class Controller:
    def __init__(self):
        self.calls = []
        self.apps = [
            release(APP),
            release(BLOCKED, unsupported=("Image needs approval",)),
        ]
        self.records = {
            APP: {
                "slug": APP,
                "name": "Pilot app",
                "version": "1.0.0",
                "version_latest": "2.0.0",
                "state": "stopped",
                "options": {},
                "repository": "pilot",
                "arch": ["amd64"],
                "update_available": True,
                "last_error": None,
            }
        }

    def catalog(self):
        return self.apps

    def repositories(self):
        return (
            SimpleNamespace(
                id="pilot",
                url="https://example.invalid/repository",
                revision="a" * 40,
                root="/an/operator/path",
                name="Pilot apps",
            ),
        )

    def installed(self):
        return list(self.records.values())

    def info(self, slug):
        return self.records[slug]

    def capabilities(self):
        return {"app_options": False, "ingress": False}

    def install(self, slug):
        self.calls.append(("install", slug, get_ident()))

    def set_ingress_panel(self, slug, enabled):
        self.records[slug]["ingress_panel"] = enabled

    def validate_options(self, slug, options):
        self.info(slug)
        return not options

    def configure(self, slug, options):
        if options:
            raise ValueError("Sensitive value from rejected options")
        self.calls.append(("configure", slug, options))

    def start(self, slug):
        self.records[slug]["state"] = "started"
        self.calls.append(("start", slug))

    def stop(self, slug):
        self.records[slug]["state"] = "stopped"
        self.calls.append(("stop", slug))

    def restart(self, slug):
        self.records[slug]["state"] = "started"
        self.calls.append(("restart", slug))

    def update(self, slug):
        self.records[slug]["version"] = "2.0.0"
        self.calls.append(("update", slug))

    def remove(self, slug):
        self.records.pop(slug)
        self.calls.append(("remove", slug))

    def logs(self, slug, lines=100):
        self.calls.append(("logs", slug, lines))
        self.info(slug)
        return "first\nsecond\nthird\n"


class SupervisorTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.controller = Controller()
        self.client = await self.enterAsyncContext(
            TestClient(TestServer(create_app(self.controller, TOKEN)))
        )
        self.headers = {"Authorization": f"Bearer {TOKEN}"}

    async def test_core_bootstrap_requires_the_exact_bearer(self):
        response = await self.client.get("/supervisor/ping")
        self.assertEqual(response.status, 401)
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        response = await self.client.get(
            "/supervisor/ping", headers={"Authorization": "Bearer unrelated"}
        )
        self.assertEqual(response.status, 403)
        self.assertEqual((await response.json())["result"], "error")
        response = await self.client.get("/supervisor/ping", headers=self.headers)
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"result": "ok", "data": True})
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        response = await self.client.get("/info", headers=self.headers)
        info = (await response.json())["data"]
        self.assertEqual(info["homeassistant"], "2026.11.3")
        self.assertEqual(info["arch"], "amd64")
        self.assertIsNone(info["hassos"])
        self.assertFalse(info["supported"])

    async def test_onboarding_capabilities_report_supported_subset(self):
        response = await self.client.post("/supervisor/update", headers=self.headers)
        self.assertEqual(response.status, 400)
        response = await self.client.post(
            "/supervisor/options", headers=self.headers, json={"diagnostics": False}
        )
        self.assertEqual(response.status, 200)
        response = await self.client.post(
            "/supervisor/options", headers=self.headers, json={"diagnostics": True}
        )
        self.assertEqual(response.status, 501)
        response = await self.client.post("/host/reboot", headers=self.headers)
        self.assertEqual(response.status, 501)
        response = await self.client.get("/os/info", headers=self.headers)
        self.assertIsNone((await response.json())["data"]["version"])

    async def read_data(self, path):
        response = await self.client.get(path, headers=self.headers)
        self.assertEqual(response.status, 200)
        return (await response.json())["data"]

    async def test_catalog_exposes_versions_and_admission_without_operator_paths(self):
        store = await self.read_data("/store")
        apps = {app["slug"]: app for app in store["addons"]}
        self.assertTrue(apps[APP]["installed"])
        self.assertEqual(apps[APP]["version"], "1.0.0")
        self.assertTrue(apps[APP]["update_available"])
        self.assertFalse(apps[BLOCKED]["available"])
        self.assertFalse(apps[BLOCKED]["installed"])
        self.assertEqual(apps[BLOCKED]["unsupported"], ["Image needs approval"])
        self.assertEqual(
            store["repositories"], await self.read_data("/store/repositories")
        )
        self.assertNotIn("root", store["repositories"][0])
        self.assertEqual(store["repositories"][0]["slug"], "pilot")
        self.assertEqual(
            (await self.read_data("/store/addons"))["addons"], store["addons"]
        )
        self.assertEqual(
            await self.read_data("/hassfleet/capabilities"),
            {"app_options": False, "ingress": False},
        )

    async def test_legacy_info_and_list_report_runtime_state(self):
        installed = await self.read_data("/addons")
        entry = installed["addons"][0]
        self.assertEqual(entry["slug"], APP)
        self.assertEqual(entry["state"], "stopped")
        self.assertNotIn("options", entry)
        self.controller.records[APP]["state"] = "starting"
        installed = await self.read_data("/addons")
        self.assertEqual(installed["addons"][0]["state"], "startup")
        info = await self.read_data(f"/addons/{APP}/info")
        self.assertEqual(info["options"], {})
        self.assertEqual(info["boot_config"], "manual_only")
        self.assertFalse(info["ingress"])
        store = await self.read_data(f"/addons/{BLOCKED}/info")
        self.assertFalse(store["installed"])
        self.assertFalse(store["available"])
        unknown = await self.client.get(
            "/addons/no-such-app/info", headers=self.headers
        )
        self.assertEqual(unknown.status, 404)

    async def post(self, path, *, json=None, headers=None):
        return await self.client.post(
            path, headers=self.headers if headers is None else headers, json=json
        )

    async def test_native_lifecycle_aliases_delegate_on_a_worker_thread(self):
        main_thread = get_ident()
        for path in (f"/addons/{APP}/install", f"/store/addons/{APP}/install"):
            response = await self.post(path, json={"background": False})
            self.assertEqual(response.status, 200)
            self.assertEqual(await response.json(), {"result": "ok", "data": {}})
        for operation, state in [
            ("start", "started"),
            ("stop", "stopped"),
            ("restart", "started"),
        ]:
            response = await self.post(f"/addons/{APP}/{operation}")
            self.assertEqual(response.status, 200)
            self.assertEqual(
                (await self.read_data(f"/addons/{APP}/info"))["state"], state
            )
        response = await self.post(
            f"/store/addons/{APP}/update", json={"backup": False}
        )
        self.assertEqual(response.status, 200)
        self.assertEqual(
            (await self.read_data(f"/addons/{APP}/info"))["version"], "2.0.0"
        )
        response = await self.post(
            f"/addons/{APP}/uninstall", json={"remove_config": False}
        )
        self.assertEqual(response.status, 200)
        self.assertEqual((await self.read_data("/addons"))["addons"], [])
        installs = [call for call in self.controller.calls if call[0] == "install"]
        self.assertEqual(len(installs), 2)
        self.assertTrue(all(call[2] != main_thread for call in installs))

    async def test_mutation_rejects_capabilities_that_cannot_be_honored(self):
        for path, body, status in [
            (f"/addons/{BLOCKED}/install", {}, 400),
            (f"/addons/{APP}/install", {"background": True}, 501),
            (f"/store/addons/{APP}/update", {"backup": True}, 501),
            (f"/addons/{APP}/uninstall", {"remove_config": True}, 501),
            (f"/addons/{APP}/start", {"path": "/unexpected"}, 400),
            (f"/addons/{APP}/options", {"options": [], "boot": "auto"}, 400),
            ("/addons/no-such-app/start", {}, 404),
        ]:
            with self.subTest(path=path, body=body):
                response = await self.post(path, json=body)
                self.assertEqual(response.status, status)
        self.assertEqual(self.controller.calls, [])

    async def test_options_are_validated_without_mutating_state(self):
        root = f"/addons/{APP}/options"
        response = await self.post(root + "/validate", json={"unsafe": True})
        self.assertEqual(response.status, 200)
        self.assertFalse((await response.json())["data"]["valid"])
        self.assertEqual(self.controller.calls, [])
        response = await self.post(root + "/validate", json={})
        self.assertTrue((await response.json())["data"]["valid"])
        response = await self.post(root, json={"options": {}})
        self.assertEqual(response.status, 200)
        self.assertEqual(self.controller.calls, [("configure", APP, {})])
        response = await self.post(root, json={"options": {"secret": "sentinel"}})
        self.assertEqual(response.status, 400)
        self.assertNotIn("Sensitive value", await response.text())

    async def test_logs_are_plain_bounded_snapshots(self):
        for suffix in ("", "/follow", "/latest"):
            response = await self.client.get(
                f"/addons/{APP}/logs{suffix}?lines=2",
                headers=self.headers,
            )
            self.assertEqual(response.status, 200)
            self.assertEqual(response.content_type, "text/plain")
            self.assertEqual(response.headers["X-HassFleet-Log-Mode"], "snapshot")
            self.assertEqual(await response.text(), "second\nthird\n")
        for lines in ("0", "1001", "unlimited"):
            response = await self.client.get(
                f"/addons/{APP}/logs?lines={lines}",
                headers=self.headers,
            )
            self.assertEqual(response.status, 400)
        self.assertEqual(self.controller.calls, [("logs", APP, 2)] * 3)

    async def test_orphaned_installed_apps_keep_existing_runtime_operations(self):
        self.controller.apps = []
        installed = (await self.read_data("/addons"))["addons"]
        self.assertEqual(len(installed), 1)
        self.assertTrue(installed[0]["detached"])
        self.assertFalse(installed[0]["available"])
        info = await self.read_data(f"/addons/{APP}/info")
        self.assertEqual(info["hostname"], "")
        response = await self.post(f"/addons/{APP}/stop")
        self.assertEqual(response.status, 200)

    async def test_controller_fail_closed_does_not_publish_internal_errors(self):
        def unresolved(_slug):
            raise RuntimeError("controller-private failure details")

        self.controller.start = unresolved
        response = await self.post(f"/addons/{APP}/start")
        self.assertEqual(response.status, 503)
        self.assertNotIn("controller-private", await response.text())

    async def test_over_limit_responses_are_rejected_without_leaking_content(self):
        self.controller.capabilities = lambda: {"large": "test-fixture" * 400_000}
        response = await self.client.get(
            "/hassfleet/capabilities", headers=self.headers
        )
        self.assertEqual(response.status, 503)
        response_text = await response.text()
        self.assertLess(len(response_text), 1024)
        self.assertNotIn("test-fixture", response_text)


class IngressIntegrationTest(IsolatedAsyncioTestCase):
    async def test_only_the_ingress_data_route_uses_cookie_authentication(self):
        from aiohttp import web

        from hassfleet.emqx import EMQX_SLUG

        class IngressFixture:
            invalidations = 0

            def __init__(self):
                self.panel_updates = []

            async def notify_panel(self, enabled):
                self.panel_updates.append(enabled)

            def invalidate(self):
                self.invalidations += 1

            def register(self, app):
                async def data(_request):
                    return web.Response(text="dashboard")

                async def session(_request):
                    return web.Response(text="core session")

                app.router.add_get(
                    "/ingress/test/dashboard", data, name="ingress-proxy"
                )
                app.router.add_post("/ingress/session", session)

            def is_proxy_request(self, request):
                return request.match_info.route.name == "ingress-proxy"

            def public_info(self, slug):
                if slug == EMQX_SLUG:
                    return {"ingress": True, "ingress_url": "/api/hassio_ingress/test/"}
                return {}

        controller = Controller()
        controller.apps.append(release(EMQX_SLUG))
        controller.records[EMQX_SLUG] = dict(
            controller.records[APP], slug=EMQX_SLUG, emqx_lab=True
        )
        ingress = IngressFixture()
        app = create_app(controller, TOKEN, ingress=ingress)
        client = await self.enterAsyncContext(TestClient(TestServer(app)))
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with client.get(f"/addons/{EMQX_SLUG}/info", headers=headers) as reply:
            self.assertEqual(
                (await reply.json())["data"]["ingress_url"], "/api/hassio_ingress/test/"
            )
        async with client.get("/ingress/test/dashboard") as reply:
            self.assertEqual(await reply.text(), "dashboard")
        async with client.get("/ingress/test/dashboard", headers=headers) as reply:
            self.assertEqual(reply.status, 403)
        async with client.post(f"/addons/{EMQX_SLUG}/stop", headers=headers) as reply:
            self.assertEqual(reply.status, 200)
        self.assertEqual(ingress.invalidations, 1)
        async with client.post(f"/addons/{APP}/stop", headers=headers) as reply:
            self.assertEqual(reply.status, 200)
        self.assertEqual(ingress.invalidations, 1)
        async with client.post("/ingress/session") as reply:
            self.assertEqual(reply.status, 401)
        async with client.post("/ingress/session", headers=headers) as reply:
            self.assertEqual(reply.status, 200)
        async with client.post(
            f"/addons/{EMQX_SLUG}/options",
            headers=headers,
            json={"ingress_panel": True},
        ) as reply:
            self.assertEqual(reply.status, 200)
        async with client.get(f"/addons/{EMQX_SLUG}/info", headers=headers) as reply:
            self.assertTrue((await reply.json())["data"]["ingress_panel"])
        async with client.post(
            f"/addons/{EMQX_SLUG}/options",
            headers=headers,
            json={"ingress_panel": "true"},
        ) as reply:
            self.assertEqual(reply.status, 400)
        async with client.post(
            f"/addons/{APP}/options", headers=headers, json={"ingress_panel": True}
        ) as reply:
            self.assertEqual(reply.status, 400)
        async with client.post(
            f"/addons/{EMQX_SLUG}/uninstall", headers=headers
        ) as reply:
            self.assertEqual(reply.status, 200)
        self.assertEqual(ingress.panel_updates, [True, False])
        async with client.get("/ingress/other/path") as reply:
            self.assertEqual(reply.status, 401)
