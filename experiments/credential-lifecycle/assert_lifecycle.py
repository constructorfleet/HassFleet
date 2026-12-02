"""Drive cookie lifecycle through the real stock Core HTTP and WebSocket APIs."""

import asyncio
import os
import time
from hashlib import sha256

from aiohttp import ClientSession, ClientTimeout
from assert_ingress import (
    CORE,
    FILE_EDITOR,
    ROUTE_PREFIX,
    add_standard_user,
    authenticated,
    command,
    owner_access_token,
    sessions,
    test_websocket,
    wait_for_onboarding,
)
from authority import SESSION_TTL

ASSETS = {
    "style.css": (
        "text/css",
        "1f8a156614b17b52f6fae24c9acd3b183d2947acf48a70a6ce7201d33f1c78b0",
    ),
    "jquery-3.6.0.min.js": (
        "application/javascript",
        "ee11e902416a1d896f538103110337b39a0e2e2606bc1faf5cd0652914891127",
    ),
}


def ingress_url(role):
    return CORE + ROUTE_PREFIX + os.environ[f"LAB_{role}_ROUTE"] + "/"


async def require_http(client, url, cookie, expected):
    async with client.get(
        url, cookies={"ingress_session": cookie} if cookie else None
    ) as response:
        assert response.status == expected, ("ingress HTTP status", response.status)


async def assert_assets(client, owner_cookie, reader_cookie):
    file_route = ingress_url("FILE")
    for asset, (media_type, digest) in ASSETS.items():
        async with client.get(
            file_route + asset, cookies={"ingress_session": owner_cookie}
        ) as response:
            assert response.status == 200, ("File editor asset", response.status)
            assert response.content_type == media_type
            assert sha256(await response.read()).hexdigest() == digest
        await require_http(client, file_route + asset, None, 401)
        await require_http(client, file_route + asset, reader_cookie, 403)
    await require_http(client, file_route, owner_cookie, 404)
    print(
        "PASS stock Core serves the pinned File editor CSS and JS bytes to owner only"
    )


async def revoke_reader(client, owner_token, reader_cookie, issued_before):
    async with authenticated(client, owner_token) as ws:
        members = await command(ws, 1, "config/auth/list")
        assert members.get("success") is True
        reader = next(
            user for user in members["result"] if user["username"] == "ingress-reader"
        )
        removed = await command(ws, 2, "config/auth/delete", user_id=reader["id"])
        assert removed.get("success") is True
        denied = await command(
            ws, 3, "supervisor/ingress/validate_session", session=reader_cookie
        )
        assert denied.get("success") is False
    await require_http(client, ingress_url("ECHO"), reader_cookie, 401)
    assert time.monotonic() - issued_before < SESSION_TTL, (
        "Cookie reached expiry during revocation test"
    )
    print("PASS Core user deletion revokes an otherwise unexpired ingress cookie")


async def assert_expiry(client, owner_token, expired_cookie):
    file_asset = ingress_url("FILE") + "style.css"
    await asyncio.sleep(SESSION_TTL + 0.2)
    await require_http(client, file_asset, expired_cookie, 401)
    async with authenticated(client, owner_token) as ws:
        denied = await command(
            ws, 1, "supervisor/ingress/validate_session", session=expired_cookie
        )
        assert denied.get("success") is False
        new = await command(ws, 2, "supervisor/ingress/session", slug=FILE_EDITOR)
        assert new.get("success") is True
        await require_http(client, file_asset, new["result"]["session"], 200)
    print("PASS expired owner cookie denied and freshly issued owner cookie accepted")


async def main():
    async with ClientSession(timeout=ClientTimeout(total=12)) as client:
        await wait_for_onboarding(client)
        owner_token = await owner_access_token(client)
        reader_token = await add_standard_user(client, owner_token)
        issued_before = time.monotonic()
        owner_cookie, reader_cookie = await sessions(client, owner_token, reader_token)
        await assert_assets(client, owner_cookie, reader_cookie)
        await test_websocket(client, reader_cookie)
        await revoke_reader(client, owner_token, reader_cookie, issued_before)
        await assert_expiry(client, owner_token, owner_cookie)


if __name__ == "__main__":
    asyncio.run(main())
