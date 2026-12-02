"""Test the stock Core ingress boundary against lab HTTP and WebSocket apps."""

import asyncio
import os
import secrets
from contextlib import asynccontextmanager

from aiohttp import ClientSession, ClientTimeout, WSMsgType

CORE = "http://127.0.0.1"
CLIENT_ID = CORE + "/"
FILE_EDITOR = "core_configurator"
ECHO = "lab_echo"
ROUTE_PREFIX = "/api/hassio_ingress/"


async def get_json(response, context):
    assert response.status == 200, (context, response.status)
    return await response.json()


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


async def exchange(client, code):
    async with client.post(
        CORE + "/auth/token",
        data={"grant_type": "authorization_code", "client_id": CLIENT_ID, "code": code},
    ) as response:
        return (await get_json(response, "OAuth token exchange"))["access_token"]


async def owner_access_token(client):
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
        code = (await get_json(response, "user onboarding"))["auth_code"]
    return await exchange(client, code)


@asynccontextmanager
async def authenticated(client, access_token):
    async with client.ws_connect(CORE + "/api/websocket") as ws:
        assert (await ws.receive_json(timeout=5))["type"] == "auth_required"
        await ws.send_json({"type": "auth", "access_token": access_token})
        assert (await ws.receive_json(timeout=5))["type"] == "auth_ok"
        yield ws


async def command(ws, command_id, command_type, **kwargs):
    await ws.send_json({"id": command_id, "type": command_type, **kwargs})
    while True:
        reply = await ws.receive_json(timeout=5)
        if reply.get("id") == command_id:
            return reply


async def add_standard_user(client, owner_token):
    username = "ingress-reader"
    password = secrets.token_urlsafe(24)
    async with authenticated(client, owner_token) as ws:
        user = await command(
            ws,
            1,
            "config/auth/create",
            name="Ingress lab user",
            group_ids=["system-users"],
        )
        assert user.get("success") is True, ("create standard user", user.get("error"))
        credentials = await command(
            ws,
            2,
            "config/auth_provider/homeassistant/create",
            user_id=user["result"]["user"]["id"],
            username=username,
            password=password,
        )
        assert credentials.get("success") is True, (
            "link credentials",
            credentials.get("error"),
        )

    async with client.post(
        CORE + "/auth/login_flow",
        json={
            "client_id": CLIENT_ID,
            "redirect_uri": CORE + "/?auth_callback=1",
            "handler": ["homeassistant", None],
        },
    ) as response:
        flow = (await get_json(response, "start standard user login"))["flow_id"]
    async with client.post(
        CORE + "/auth/login_flow/" + flow,
        json={"client_id": CLIENT_ID, "username": username, "password": password},
    ) as response:
        code = (await get_json(response, "standard user login"))["result"]
    return await exchange(client, code)


async def sessions(client, owner_token, reader_token):
    async with authenticated(client, owner_token) as ws:
        owner = await command(ws, 1, "supervisor/ingress/session", slug=FILE_EDITOR)
        assert owner.get("success") is True, ("owner session", owner.get("error"))
    async with authenticated(client, reader_token) as ws:
        denied = await command(ws, 1, "supervisor/ingress/session", slug=FILE_EDITOR)
        assert (
            denied.get("success") is False and denied["error"]["code"] == "unauthorized"
        )
        reader = await command(ws, 2, "supervisor/ingress/session", slug=ECHO)
        assert reader.get("success") is True, (
            "standard user session",
            reader.get("error"),
        )
    print("PASS stock Core denies restricted session to a standard user")
    return owner["result"]["session"], reader["result"]["session"]


async def test_http(client, owner_cookie, reader_cookie):
    url = CORE + ROUTE_PREFIX + os.environ["LAB_FILE_ROUTE"] + "/"
    for cookie, expected in [(None, 401), ("invalid", 401), (reader_cookie, 403)]:
        cookies = {"ingress_session": cookie} if cookie else None
        async with client.get(url, cookies=cookies) as response:
            assert response.status == expected, (
                "negative File editor ingress",
                response.status,
            )
    async with client.get(url, cookies={"ingress_session": owner_cookie}) as response:
        assert response.status == 200, (
            "authenticated File editor HTML",
            response.status,
        )
        body = (await response.text()).lower()
        assert "hass configurator" in body or "file editor" in body
    print(
        "PASS owner reaches stock File editor HTML over Swarm; absent/invalid cookies and a valid standard-user cookie are denied"
    )


async def test_websocket(client, reader_cookie):
    url = CORE + ROUTE_PREFIX + os.environ["LAB_ECHO_ROUTE"] + "/"
    marker = "echo:" + secrets.token_hex(8)
    async with client.ws_connect(
        url, headers={"Cookie": "ingress_session=" + reader_cookie}
    ) as ws:
        await ws.send_str(marker)
        assert await ws.receive_str(timeout=5) == marker
        await ws.send_bytes(b"binary-echo")
        assert await ws.receive_bytes(timeout=5) == b"binary-echo"
    print(
        "PASS stock Core forwards authenticated text and binary WebSocket frames across Swarm"
    )
    async with client.get(url) as response:
        assert response.status == 401, ("cookieless echo HTTP request", response.status)

    # Core writes the downstream upgrade before checking the upstream upgrade.
    # The upstream HTTP denial may end the downstream channel with a frame error.
    async with client.ws_connect(url) as ws:
        reply = await ws.receive(timeout=5)
        assert (
            reply.type
            in {WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING, WSMsgType.ERROR}
            and ws.closed
        ), ("cookieless WebSocket terminal state", reply.type.name)
        print(
            f"PASS cookieless WebSocket yields no app frames and closes ({reply.type.name})"
        )


async def main():
    async with ClientSession(timeout=ClientTimeout(total=12)) as client:
        await wait_for_onboarding(client)
        owner_token = await owner_access_token(client)
        reader_token = await add_standard_user(client, owner_token)
        owner_cookie, reader_cookie = await sessions(client, owner_token, reader_token)
        await test_http(client, owner_cookie, reader_cookie)
        await test_websocket(client, reader_cookie)


if __name__ == "__main__":
    asyncio.run(main())
