import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hassfleet.ingress import Ingress

SLUG = "a0d7b954_emqx"
OWNER = "a" * 32
READER = "b" * 32
COOKIE = "ingress_session"


class IngressTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.panel_pushes = []
        self.users = [
            {
                "id": OWNER,
                "is_active": True,
                "is_owner": True,
                "group_ids": ["system-admin"],
            },
            {
                "id": READER,
                "is_active": True,
                "is_owner": False,
                "group_ids": ["system-users"],
            },
        ]
        self.running = True
        self.reply = None
        self.pause_next_identity = None

        async def dashboard(request):
            self.calls.append(
                (request.method, request.path_qs, request.headers, await request.read())
            )
            if self.reply is not None:
                if isinstance(self.reply, web.HTTPException):
                    raise self.reply
                return self.reply
            return web.Response(
                body=b"dashboard reply",
                content_type="text/plain",
                headers={"Set-Cookie": "emqx=private", "Server": "EMQX"},
            )

        backend = web.Application()
        backend.router.add_route("*", "/{path:.*}", dashboard)
        server = TestServer(backend)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        self.backend = str(server.make_url("/"))

        async def core_users(request):
            socket = web.WebSocketResponse()
            await socket.prepare(request)
            await socket.send_json({"type": "auth_ok"})
            command = await socket.receive_json()
            if command == {"id": 1, "type": "config/auth/list"}:
                if self.pause_next_identity is not None:
                    ready, release = self.pause_next_identity
                    self.pause_next_identity = None
                    ready.set()
                    await release.wait()
                await socket.send_json(
                    {"id": 1, "type": "result", "success": True, "result": self.users}
                )
            await socket.close()
            return socket

        async def core_panel(request):
            self.panel_pushes.append((request.method, request.match_info["slug"]))
            return web.Response()

        core = web.Application()
        core.router.add_route("*", "/api/hassio_push/panel/{slug}", core_panel)
        core.router.add_get("/api/websocket", core_users)
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.socket = Path(scratch.name) / "core.sock"
        self.core = web.AppRunner(core)
        await self.core.setup()
        self.addAsyncCleanup(self.core.cleanup)
        await web.UnixSite(self.core, self.socket).start()
        self.client, self.ingress = await self.open_client()

    async def open_client(self, **settings):
        async def running():
            return self.running

        ingress = Ingress(
            slug=SLUG,
            backend_url=self.backend,
            core_socket=self.socket,
            app_status=running,
            **settings,
        )

        @web.middleware
        async def core_bearer(request, handler):
            if (
                not ingress.is_proxy_request(request)
                and request.headers.get("Authorization") != "Bearer core"
            ):
                raise web.HTTPUnauthorized
            return await handler(request)

        app = web.Application(middlewares=[core_bearer])
        ingress.register(app)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client, ingress

    @staticmethod
    def path(ingress, suffix=""):
        return (
            ingress.public_info(SLUG)["ingress_url"].replace(
                "/api/hassio_ingress/", "/ingress/"
            )
            + suffix
        )

    async def session(self, user=OWNER, *, client=None, expected=200):
        client = client or self.client
        async with client.post(
            "/ingress/session",
            json={"user_id": user},
            headers={"Authorization": "Bearer core"},
        ) as response:
            self.assertEqual(response.status, expected)
            if expected == 200:
                return (await response.json())["data"]["session"]

    async def test_pinned_dashboard_fonts_accept_numeric_cache_version(self):
        token = await self.session()
        path = self.path(self.ingress, "static/iconfont-B6rXyv5A.woff2")
        async with self.client.get(
            path + "?t=1759994469463", cookies={COOKIE: token}
        ) as reply:
            self.assertEqual(reply.status, 200)
        for query in ("?t=external", "?t=1&t=2"):
            async with self.client.get(path + query, cookies={COOKIE: token}) as reply:
                self.assertEqual(reply.status, 400)
        self.assertEqual(len(self.calls), 1)

    async def test_sidebar_preference_controls_discovery_and_push(self):
        enabled = False

        async def panel_enabled():
            return enabled

        client, ingress = await self.open_client(panel_enabled=panel_enabled)
        headers = {"Authorization": "Bearer core"}
        async with client.get("/ingress/panels", headers=headers) as response:
            self.assertEqual((await response.json())["data"]["panels"], {})
        enabled = True
        self.running = False
        await ingress.notify_panel(True)
        async with client.get("/ingress/panels", headers=headers) as response:
            self.assertTrue((await response.json())["data"]["panels"][SLUG]["admin"])
        await ingress.notify_panel(False)
        self.assertEqual(self.panel_pushes, [("POST", SLUG), ("DELETE", SLUG)])

    async def test_core_routes_and_admin_lookup_gate_the_single_app(self):
        self.assertEqual(self.ingress.public_info("other_app"), {})
        async with self.client.get("/ingress/panels") as response:
            self.assertEqual(response.status, 401)
        async with self.client.get(
            "/ingress/panels", headers={"Authorization": "Bearer core"}
        ) as response:
            panel = (await response.json())["data"]["panels"][SLUG]
            self.assertTrue(panel["admin"])
        self.assertEqual((await self.client.get(self.path(self.ingress))).status, 401)
        await self.session(READER, expected=403)
        token = await self.session()
        self.users[0]["is_active"] = False
        async with self.client.get(
            self.path(self.ingress), cookies={COOKIE: token}
        ) as response:
            self.assertEqual(response.status, 403)
        self.assertEqual(self.calls, [])

    async def test_core_proxy_canonicalizes_headers_and_preserves_dashboard_bearer(
        self,
    ):
        token = await self.session()
        path = self.path(self.ingress, "api/v5/nodes")
        headers = {
            "Authorization": "Bearer dashboard.jwt",
            "X-Ingress-Path": "/client/fake",
            "X-Hass-Source": "forged",
            "X-Forwarded-Host": "outside.invalid",
        }
        async with self.client.get(
            path + "?limit=2",
            cookies={COOKIE: token, "hass": "cookie"},
            headers=headers,
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(await response.text(), "dashboard reply")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertNotIn("EMQX", response.headers.get("Server", ""))
        _, got_path, forwarded, _ = self.calls[0]
        self.assertEqual(got_path, "/api/v5/nodes?limit=2")
        self.assertEqual(forwarded["Authorization"], "Bearer dashboard.jwt")
        self.assertEqual(
            forwarded["X-Ingress-Path"],
            self.ingress.public_info(SLUG)["ingress_url"].rstrip("/"),
        )
        for name in ("Cookie", "X-Hass-Source", "X-Forwarded-Host"):
            self.assertNotIn(name, forwarded)

    async def test_allowlist_denies_upgrade_unscoped_paths_and_external_redirect(self):
        token = await self.session()
        for suffix in ("api/v5/connectors", "static/../api/v5/connectors", "mqtt"):
            async with self.client.get(
                self.path(self.ingress, suffix), cookies={COOKIE: token}
            ) as response:
                self.assertEqual(response.status, 404)
        async with self.client.get(
            self.path(self.ingress, "static/index.js"),
            cookies={COOKIE: token},
            headers={"Upgrade": "websocket"},
        ) as response:
            self.assertEqual(response.status, 400)
        self.assertEqual(self.calls, [])
        self.reply = web.HTTPFound("https://outside.invalid/dashboard")
        async with self.client.get(
            self.path(self.ingress), cookies={COOKIE: token}, allow_redirects=False
        ) as response:
            self.assertEqual(response.status, 502)
            self.assertNotIn("Location", response.headers)

    async def test_login_accepts_scram_but_limits_body_and_attempts(self):
        client, ingress = await self.open_client(login_limit=2)
        token = await self.session(client=client)
        for suffix in ("api/v5/login/challenge", "api/v5/login/verify"):
            async with client.post(
                self.path(ingress, suffix),
                cookies={COOKIE: token},
                json={"username": "admin"},
            ) as response:
                self.assertEqual(response.status, 200)
        async with client.post(
            self.path(ingress, "api/v5/login"),
            cookies={COOKIE: token},
            json={"username": "admin"},
        ) as response:
            self.assertEqual(response.status, 429)
        async with client.post(
            self.path(ingress, "api/v5/users/admin/change_pwd"),
            cookies={COOKIE: token},
            json={"new_pwd": "X" * 9000},
        ) as response:
            self.assertEqual(response.status, 413)
        self.assertEqual(len(self.calls), 2)

    async def test_expiry_invalidation_and_exact_transport_peer(self):
        client, ingress = await self.open_client(session_ttl=0.05)
        token = await self.session(client=client)
        await asyncio.sleep(0.07)
        async with client.post(
            "/ingress/validate_session",
            json={"session": token},
            headers={"Authorization": "Bearer core"},
        ) as response:
            self.assertEqual(response.status, 401)
        token = await self.session()
        self.running = False
        async with self.client.get(
            self.path(self.ingress), cookies={COOKIE: token}
        ) as response:
            self.assertEqual(response.status, 503)
        self.running = True
        async with self.client.get(
            self.path(self.ingress), cookies={COOKIE: token}
        ) as response:
            self.assertEqual(response.status, 401)
        client, ingress = await self.open_client(core_peer="127.0.0.2")
        async with client.get(
            self.path(ingress), headers={"X-Forwarded-For": "127.0.0.2"}
        ) as response:
            self.assertEqual(response.status, 403)
        self.assertEqual(self.calls, [])

    async def test_keepalive_does_not_revoke_inflight_anonymous_asset_get(self):
        token = await self.session()
        ready, release = asyncio.Event(), asyncio.Event()
        self.pause_next_identity = (ready, release)
        async with asyncio.TaskGroup() as pending:
            proxy = pending.create_task(
                self.client.get(
                    self.path(self.ingress, "static/index.js"), cookies={COOKIE: token}
                )
            )
            try:
                await asyncio.wait_for(ready.wait(), 5)
                async with self.client.post(
                    "/ingress/validate_session",
                    json={"session": token},
                    headers={"Authorization": "Bearer core"},
                ) as response:
                    self.assertEqual(response.status, 200)
            finally:
                release.set()
        async with proxy.result() as response:
            self.assertEqual(response.status, 200)

    async def test_dashboard_features_requires_and_forwards_emqx_bearer(self):
        token = await self.session()
        path = self.path(self.ingress, "api/v5/features")
        async with self.client.get(path, cookies={"ingress_session": token}) as reply:
            self.assertEqual(reply.status, 401)
        self.assertEqual(self.calls, [])
        async with self.client.get(
            path,
            cookies={"ingress_session": token},
            headers={"Authorization": "Bearer dashboard.jwt"},
        ) as reply:
            self.assertEqual(reply.status, 200)
        self.assertEqual(self.calls[0][2]["Authorization"], "Bearer dashboard.jwt")

    async def test_builtin_mqtt_auth_and_readonly_clients_use_dashboard_bearer(self):
        token = await self.session()
        headers = {"Authorization": "Bearer dashboard"}
        user_path = "api/v5/authentication/password_based:built_in_database/users"
        create_chain = {
            "mechanism": "password_based",
            "backend": "built_in_database",
            "enable": True,
            "user_id_type": "username",
            "password_hash_algorithm": {"name": "sha256", "salt_position": "suffix"},
        }
        for method, path, data in (
            ("GET", "api/v5/clients?limit=15", None),
            ("GET", user_path + "?like_user_id=bench", None),
            ("POST", "api/v5/authentication", create_chain),
            (
                "POST",
                user_path,
                {
                    "user_id": "bench",
                    "password": "synthetic-only",
                    "is_superuser": False,
                },
            ),
            ("PUT", user_path + "/bench", {"password": "updated-synthetic-only"}),
        ):
            async with self.client.request(
                method,
                self.path(self.ingress, path),
                json=data,
                headers=headers,
                cookies={COOKIE: token},
            ) as response:
                self.assertEqual(response.status, 200, (method, path))
        for path, data in (
            ("api/v5/authentication", create_chain | {"bootstrap_file": "/etc/passwd"}),
            ("api/v5/authentication", create_chain | {"backend": "http"}),
            (
                user_path,
                {
                    "user_id": "bench",
                    "password": "synthetic-only",
                    "is_superuser": True,
                },
            ),
        ):
            async with self.client.post(
                self.path(self.ingress, path),
                json=data,
                headers=headers,
                cookies={COOKIE: token},
            ) as response:
                self.assertEqual(response.status, 400)
        self.assertEqual(len(self.calls), 5)
        self.assertTrue(
            all(call[2]["Authorization"] == "Bearer dashboard" for call in self.calls)
        )

    def test_rejects_operator_targets_that_are_not_plain_internal_ip_urls(self):
        for url in (
            "http://localhost:18083",
            "http://8.8.8.8:18083",
            "http://127.0.0.1",
            "http://127.0.0.1:18083/@example.org",
            "http://user@127.0.0.1:18083",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                Ingress(slug=SLUG, backend_url=url, core_socket=self.socket)
