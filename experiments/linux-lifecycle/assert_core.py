"""Drive the native stock Core API from the signed-off Linux guest."""

import argparse
import asyncio
from pathlib import Path

from aiohttp import ClientSession, ClientTimeout

ORIGIN = "http://127.0.0.1:18123"
CLIENT = ORIGIN + "/"
SLUG = "core_mosquitto"
APP = f"/addons/{SLUG}"
USERNAME = "lifecycle-lab"


async def send(client, path, *, fields, form=False):
    body = {"data" if form else "json": fields}
    async with client.post(ORIGIN + path, **body) as response:
        if response.status != 200:
            raise RuntimeError(f"Core refused {path} with HTTP {response.status}")
        return await response.json()


async def access_token(client, password):
    async with client.get(ORIGIN + "/api/onboarding") as response:
        onboarding = await response.json() if response.status == 200 else []
    if any(step["step"] == "user" and not step["done"] for step in onboarding):
        reply = await send(
            client,
            "/api/onboarding/users",
            fields={
                "name": "HassFleet lifecycle lab",
                "username": USERNAME,
                "password": password,
                "client_id": CLIENT,
                "language": "en",
            },
        )
        code = reply["auth_code"]
    else:
        flow = await send(
            client,
            "/auth/login_flow",
            fields={
                "client_id": CLIENT,
                "redirect_uri": ORIGIN + "/?auth_callback=1",
                "handler": ["homeassistant", None],
            },
        )
        login = await send(
            client,
            "/auth/login_flow/" + flow["flow_id"],
            fields={"client_id": CLIENT, "username": USERNAME, "password": password},
        )
        assert login.get("type") == "create_entry", "Stock Core owner login failed"
        code = login["result"]

    token = await send(
        client,
        "/auth/token",
        fields={"grant_type": "authorization_code", "client_id": CLIENT, "code": code},
        form=True,
    )
    return token["access_token"]


class Supervisor:
    def __init__(self, websocket):
        self.websocket = websocket
        self.last_id = 0

    async def call(self, endpoint, method="get", data=None):
        self.last_id += 1
        await self.websocket.send_json(
            {
                "id": self.last_id,
                "type": "supervisor/api",
                "endpoint": endpoint,
                "method": method,
                "data": data or {},
                "timeout": None,
            }
        )
        reply = await self.websocket.receive_json(timeout=35)
        assert reply["id"] == self.last_id and reply.get("success"), (
            endpoint,
            (reply.get("error") or {}).get("code"),
        )
        return reply["result"]


async def check_logs(client, token):
    headers = {"Authorization": f"Bearer {token}"}
    for _ in range(18):
        async with client.get(
            ORIGIN + f"/api/hassio{APP}/logs", headers=headers
        ) as response:
            assert response.status == 200, "Core native logs did not return HTTP 200"
            if "Starting mosquitto MQTT broker" in await response.text():
                print(
                    "CORE HTTP PASS authenticated app log contains actual startup marker"
                )
                return
        await asyncio.sleep(1)
    raise RuntimeError("Mosquitto startup log marker did not arrive")


async def main(phase, password):
    async with ClientSession(timeout=ClientTimeout(total=20)) as client:
        token = await access_token(client, password)
        async with client.ws_connect(ORIGIN + "/api/websocket") as ws:
            assert (await ws.receive_json(timeout=10))["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": token})
            assert (await ws.receive_json(timeout=10))["type"] == "auth_ok"
            supervisor = Supervisor(ws)
            if phase == "start":
                store = await supervisor.call("/store")
                entry = next(app for app in store["addons"] if app["slug"] == SLUG)
                assert entry["version_latest"] == "7.1.3" and not entry["installed"]
                print("CORE WS PASS pinned Mosquitto appears in the native catalog API")
                await supervisor.call(f"{APP}/install", "post")
                assert (await supervisor.call(f"{APP}/info"))["state"] == "stopped"
                print("CORE WS PASS install returns stopped state")
                setting = {"require_certificate": True}
                result = await supervisor.call(
                    f"{APP}/options/validate", "post", setting
                )
                assert result["valid"] is True
                await supervisor.call(f"{APP}/options", "post", {"options": setting})
                assert (await supervisor.call(f"{APP}/info"))["options"] == setting
                print("CORE WS PASS configure writes and reads the admitted setting")
                await supervisor.call(f"{APP}/start", "post")
                assert (await supervisor.call(f"{APP}/info"))["state"] == "started"
                print("CORE WS PASS start returns started state")
                await check_logs(client, token)
            else:
                await supervisor.call(f"{APP}/stop", "post")
                assert (await supervisor.call(f"{APP}/info"))["state"] == "stopped"
                print("CORE WS PASS stop returns stopped state")
                await supervisor.call(
                    f"{APP}/uninstall", "post", {"remove_config": False}
                )
                installed = await supervisor.call("/addons")
                assert all(app["slug"] != SLUG for app in installed["addons"])
                assert not (await supervisor.call(f"{APP}/info"))["installed"]
                print(
                    "CORE WS PASS uninstall removes app from native installed catalog"
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["start", "finish"])
    parser.add_argument("--password-file", required=True, type=Path)
    parsed = parser.parse_args()
    assert parsed.password_file.stat().st_mode & 0o077 == 0, (
        "A private password file is required"
    )
    asyncio.run(main(parsed.phase, parsed.password_file.read_text().strip()))
