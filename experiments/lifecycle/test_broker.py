"""Exercise the broker's public Unix HTTP contract without a real Engine."""

import tempfile
import unittest
from pathlib import Path

from aiohttp import ClientSession, UnixConnector, web
from broker import create_app


class BrokerContract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(directory)
        self.calls = []

        async def engine(request):
            self.calls.append((request.method, request.path))
            return web.json_response({"message": "No such service"}, status=404)

        engine_app = web.Application()
        engine_app.router.add_route("*", "/{path:.*}", engine)
        self.engine_socket = root / "engine.sock"
        await self.serve(engine_app, self.engine_socket)
        self.socket = root / "broker.sock"
        await self.serve(
            create_app(
                self.engine_socket, root, "lab-manager", "lab-overlay", "lab-token"
            ),
            self.socket,
        )
        self.client = await self.enterAsyncContext(
            ClientSession(connector=UnixConnector(path=self.socket))
        )

    async def serve(self, app, socket):
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.UnixSite(runner, socket).start()

    async def test_absent_service_is_reported_from_engine(self):
        async with self.client.get("http://broker/status") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(await response.json(), {"installed": False})
        self.assertEqual(self.calls, [("GET", "/services/core-mosquitto")])

    async def test_arbitrary_engine_routes_and_install_specs_are_denied(self):
        async with self.client.get("http://broker/containers/json") as response:
            self.assertEqual(response.status, 404)
        async with self.client.post(
            "http://broker/install", json={"image": "other-image"}
        ) as response:
            self.assertEqual(response.status, 400)
        self.assertEqual(self.calls, [])
