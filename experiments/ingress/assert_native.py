"""Exercise stock Core's user authentication and forwarding to File editor."""

import asyncio
import os
import secrets

from aiohttp import ClientSession, ClientTimeout

CORE = "http://127.0.0.1"
CLIENT_ID = CORE + "/"
APP = "core_configurator"
INGRESS_PATH = "/api/hassio_ingress/" + os.environ["LAB_ROUTE_TOKEN"] + "/"


async def wait_for_onboarding(client):
    for _ in range(90):
        try:
            async with client.get(
                CORE + "/api/onboarding", allow_redirects=False
            ) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        await asyncio.sleep(1)
    raise RuntimeError("Core did not expose onboarding")


async def credentials(client):
    async with client.post(
        CORE + "/api/onboarding/users",
        json={
            "name": "Ingress lab owner",
            "username": "ingress-lab",
            "password": secrets.token_urlsafe(24),
            "client_id": CLIENT_ID,
            "language": "en",
        },
    ) as response:
        assert response.status == 200, ("user onboarding", response.status)
        code = (await response.json())["auth_code"]
    async with client.post(
        CORE + "/auth/token",
        data={"grant_type": "authorization_code", "client_id": CLIENT_ID, "code": code},
    ) as response:
        assert response.status == 200, ("oauth token exchange", response.status)
        return (await response.json())["access_token"]


async def main():
    async with ClientSession(timeout=ClientTimeout(total=12)) as client:
        await wait_for_onboarding(client)

        async with client.get(CORE + INGRESS_PATH) as response:
            assert response.status == 401, ("no ingress session", response.status)
        print("PASS Core forwards cookie-less ingress and gateway denies HTTP 401")

        async with client.ws_connect(CORE + "/api/websocket") as ws:
            assert (await ws.receive_json())["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": "invalid"})
            assert (await ws.receive_json())["type"] == "auth_invalid"
        print("PASS Core rejects unauthenticated WebSocket session requester")

        access_token = await credentials(client)
        async with client.ws_connect(CORE + "/api/websocket") as ws:
            assert (await ws.receive_json())["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": access_token})
            assert (await ws.receive_json())["type"] == "auth_ok"
            await ws.send_json(
                {"id": 1, "type": "supervisor/ingress/session", "slug": APP}
            )
            reply = await ws.receive_json()
            assert reply.get("success") is True, ("ingress session", reply.get("error"))
            session = reply["result"]["session"]

        async with client.get(
            CORE + INGRESS_PATH, cookies={"ingress_session": session}
        ) as response:
            assert response.status == 200, ("authenticated app HTML", response.status)
            body = (await response.text()).lower()
            assert "hass configurator" in body or "file editor" in body
        print("PASS HA-authenticated user session opens genuine File editor HTML")

        async with client.get(
            CORE + INGRESS_PATH, cookies={"ingress_session": "invalid"}
        ) as response:
            assert response.status == 401, ("invalid ingress session", response.status)
        print("PASS Core forwards invalid session cookie and gateway denies HTTP 401")


if __name__ == "__main__":
    asyncio.run(main())
