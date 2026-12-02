"""Private Unix-socket broker restricted to one pinned lab service."""

import asyncio
import json
import os
import struct
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout, UnixConnector, web

APP = "core-mosquitto"
LABEL = "org.hassfleet.lifecycle"
IMAGE_DIGEST = (
    "@sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1"
)
SERVICE = f"/services/{APP}"


class Engine:
    def __init__(self, socket):
        self.socket = socket

    async def call(self, method, path, *, absent=False, raw=False, **kwargs):
        try:
            async with (
                ClientSession(
                    connector=UnixConnector(path=self.socket),
                    timeout=ClientTimeout(total=20),
                ) as client,
                client.request(method, f"http://engine{path}", **kwargs) as response,
            ):
                if response.status == 404 and absent:
                    return None
                if response.status >= 400:
                    raise web.HTTPServiceUnavailable(
                        text="Lab Engine refused the operation"
                    )
                body = await response.read()
                if raw:
                    return body
                return json.loads(body) if body else None
        except (ClientError, TimeoutError, json.JSONDecodeError):
            raise web.HTTPServiceUnavailable(text="Lab Engine unavailable") from None


class Mosquitto:
    def __init__(self, engine, root, node, network, app_token):
        self.engine = engine
        self.root = root
        self.node = node
        self.network = network
        self.app_token = app_token
        self.lock = asyncio.Lock()

    async def existing(self):
        service = await self.engine.call("GET", SERVICE, absent=True)
        if service and service["Spec"].get("Labels", {}).get(LABEL) != "mosquitto":
            raise web.HTTPConflict(text="A foreign service owns the lab name")
        return service

    async def running_tasks(self):
        return await self.engine.call(
            "GET",
            "/containers/json",
            params={
                "filters": json.dumps(
                    {"label": [f"com.docker.swarm.service.name={APP}"]}
                )
            },
        )

    def options(self):
        return json.loads((self.root / "options" / "options.json").read_text())

    def write_options(self, options):
        path = self.root / "options" / "options.json"
        temporary = path.with_suffix(".json.new")
        temporary.write_text(json.dumps(options), encoding="utf-8")
        temporary.replace(path)

    async def status(self):
        service = await self.existing()
        if not service:
            return {"installed": False}
        running = bool(await self.running_tasks())
        replicas = service["Spec"]["Mode"]["Replicated"]["Replicas"]
        state = "started" if replicas and running else "stopped"
        if bool(replicas) != running:
            state = "startup" if replicas else "unknown"
        return {
            "installed": True,
            "state": state,
            "options": {"require_certificate": self.options()["require_certificate"]},
        }

    async def install(self):
        if await self.existing():
            return
        manifest = json.loads((self.root / "manifest.json").read_text())
        if (
            manifest["slug"] != "mosquitto"
            or manifest["image"] != "ghcr.io/home-assistant/app-mosquitto"
            or manifest["version"] != "7.1.3"
            or manifest["map"] != ["ssl", "share"]
            or manifest["ports"]["1883/tcp"] != 1883
        ):
            raise web.HTTPServiceUnavailable(text="Unexpected admitted lab manifest")
        await self.engine.call(
            "POST",
            "/services/create",
            json={
                "Name": APP,
                "Labels": {LABEL: "mosquitto"},
                "Mode": {"Replicated": {"Replicas": 0}},
                "TaskTemplate": {
                    "ContainerSpec": {
                        "Image": f"{manifest['image']}:{manifest['version']}{IMAGE_DIGEST}",
                        "Hostname": APP,
                        "Env": [f"SUPERVISOR_TOKEN={self.app_token}"],
                        "Mounts": [
                            {
                                "Type": "bind",
                                "Source": f"/lab/{name}",
                                "Target": f"/{name}",
                                "ReadOnly": name != "data",
                            }
                            for name in ["data", *manifest["map"]]
                        ]
                        + [
                            {
                                "Type": "bind",
                                "Source": "/lab/options/options.json",
                                "Target": "/data/options.json",
                                "ReadOnly": True,
                            }
                        ],
                        "StopGracePeriod": 30_000_000_000,
                    },
                    "Placement": {"Constraints": [f"node.hostname=={self.node}"]},
                    "Networks": [{"Target": self.network}],
                    "LogDriver": {"Name": "json-file"},
                },
                "UpdateConfig": {"Order": "stop-first"},
            },
        )

    async def configure(self, service, require_certificate):
        if (
            service["Spec"]["Mode"]["Replicated"]["Replicas"]
            or await self.running_tasks()
        ):
            raise web.HTTPConflict(text="Stop the lab broker before editing")
        self.write_options(
            {**self.options(), "require_certificate": require_certificate}
        )

    async def scale(self, service, count):
        spec = service["Spec"]
        replicas = spec["Mode"]["Replicated"]
        if replicas["Replicas"] != count:
            replicas["Replicas"] = count
            await self.engine.call(
                "POST",
                f"/services/{service['ID']}/update",
                params={"version": service["Version"]["Index"]},
                json=spec,
            )
        for _ in range(80):
            if bool(await self.running_tasks()) == bool(count):
                return
            await asyncio.sleep(0.25)
        raise web.HTTPServiceUnavailable(text="Lab task did not converge")

    async def logs(self, service):
        frames = await self.engine.call(
            "GET",
            f"/services/{service['ID']}/logs",
            raw=True,
            params={"stdout": "true", "stderr": "true", "tail": "80"},
        )
        lines = []
        while frames:
            if len(frames) < 8:
                raise web.HTTPServiceUnavailable(text="Incomplete Engine log header")
            size = struct.unpack(">I", frames[4:8])[0]
            if size > len(frames) - 8:
                raise web.HTTPServiceUnavailable(text="Incomplete Engine log frame")
            lines.append(frames[8 : 8 + size])
            frames = frames[8 + size :]
        return b"".join(lines).decode("utf-8", errors="replace")


def create_app(socket, root, node, network, app_token):
    broker = Mosquitto(Engine(socket), root, node, network, app_token)

    async def status(_request):
        async with broker.lock:
            return web.json_response(await broker.status())

    async def action(request):
        verb = request.match_info["verb"]
        try:
            payload = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="Expected a JSON request object") from None
        if verb == "configure":
            if (
                not isinstance(payload, dict)
                or set(payload) != {"require_certificate"}
                or type(payload["require_certificate"]) is not bool
            ):
                raise web.HTTPBadRequest(
                    text="Expected the admitted Boolean lab option"
                )
        elif payload != {}:
            raise web.HTTPBadRequest(text="The broker accepts fixed actions only")

        async with broker.lock:
            if verb == "install":
                await broker.install()
                return web.json_response({})
            service = await broker.existing()
            if not service:
                raise web.HTTPNotFound(text="Lab broker is absent")
            if verb == "configure":
                await broker.configure(service, payload["require_certificate"])
            elif verb == "start":
                await broker.scale(service, 1)
            elif verb == "stop":
                await broker.scale(service, 0)
            elif verb == "remove":
                await broker.scale(service, 0)
                await broker.engine.call("DELETE", f"/services/{service['ID']}")
            elif verb == "logs":
                return web.json_response({"text": await broker.logs(service)})
        return web.json_response({})

    app = web.Application(client_max_size=4096)
    app.router.add_get("/status", status)
    app.router.add_post("/{verb:install|configure|start|stop|remove|logs}", action)
    return app


if __name__ == "__main__":
    os.umask(0o007)
    web.run_app(
        create_app(
            "/engine/docker.sock",
            Path("/lab"),
            os.environ["LAB_NODE"],
            os.environ["LAB_NETWORK"],
            os.environ["LAB_APP_TOKEN"],
        ),
        path="/control/broker.sock",
        access_log=None,
    )
