"""Exercise stock Core ingress against the real pinned EMQX dashboard."""

import asyncio
import os
import secrets
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from aiohttp import ClientSession, ClientTimeout
from assert_ingress import (
    CORE,
    add_standard_user,
    authenticated,
    command,
    owner_access_token,
    wait_for_onboarding,
)

EMQX = "local_emqx"
READER = "lab_reader"
TTL = 30


class ScriptSource(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources = []

    def handle_starttag(self, tag, attributes):
        source = dict(attributes).get("src")
        if tag == "script" and source and source.split("?")[0].endswith(".js"):
            self.sources.append(source)


def cookies(session):
    return {"ingress_session": session} if session else None


async def open_session(client, token, slug, *, allowed=True):
    async with authenticated(client, token) as ws:
        reply = await command(ws, 1, "supervisor/ingress/session", slug=slug)
    if not allowed:
        assert (
            reply.get("success") is False and reply["error"]["code"] == "unauthorized"
        )
        return None
    assert reply.get("success") is True, (
        "Core did not issue the requested ingress session"
    )
    return reply["result"]["session"]


async def check_status(client, url, expected, session=None):
    async with client.get(
        url, cookies=cookies(session), allow_redirects=False
    ) as response:
        assert response.status == expected, (
            "Unexpected ingress HTTP status",
            response.status,
            expected,
        )


async def dashboard(client, url, session):
    async with client.get(
        url, cookies=cookies(session), allow_redirects=False
    ) as response:
        assert response.status == 200, ("Dashboard entry point", response.status)
        html = await response.text()
    assert "emqx" in html.lower()
    scripts = ScriptSource()
    scripts.feed(html)
    assert scripts.sources, "Dashboard did not declare a JavaScript asset"
    asset_url = urljoin(url, scripts.sources[0])
    assert urlsplit(asset_url).netloc == urlsplit(url).netloc and urlsplit(
        asset_url
    ).path.startswith(urlsplit(url).path), (
        "Dashboard asset escaped the Core ingress prefix"
    )
    await check_status(client, asset_url, 401)
    async with client.get(
        asset_url, cookies=cookies(session), allow_redirects=False
    ) as response:
        assert response.status == 200, ("Dashboard JavaScript asset", response.status)
        assert "javascript" in response.content_type
        assert len(await response.read()) > 1000
    print(
        "PASS stock Core serves pinned EMQX dashboard HTML and its authenticated JavaScript asset"
    )


async def login(client, url, session, password, expected):
    async with client.post(
        url + "api/v5/login",
        cookies=cookies(session),
        json={"username": "admin", "password": password},
    ) as response:
        assert response.status == expected, (
            "EMQX dashboard login",
            response.status,
            expected,
        )
        return (await response.json())["token"] if expected == 200 else None


async def rotate(client, url, session):
    await check_status(client, url + "api/v5/nodes", 401, session)
    default = "public"
    password = "Hf1!" + secrets.token_urlsafe(24)
    token = await login(client, url, session, default, 200)
    async with client.post(
        url + "api/v5/users/admin/change_pwd",
        cookies=cookies(session),
        headers={"Authorization": f"Bearer {token}"},
        json={"old_pwd": default, "new_pwd": password},
    ) as response:
        assert response.status == 204, (
            "EMQX dashboard password rotation",
            response.status,
        )
    await login(client, url, session, default, 401)
    token = await login(client, url, session, password, 200)
    async with client.get(
        url + "api/v5/nodes",
        cookies=cookies(session),
        headers={"Authorization": f"Bearer {token}"},
    ) as response:
        assert response.status == 200, ("EMQX dashboard protected API", response.status)
        assert await response.json()
    print(
        "PASS dashboard keeps its own authentication and rotates the stock first-run password"
    )


async def main():
    route = os.environ["LAB_EMQX_ROUTE"]
    url = f"{CORE}/api/hassio_ingress/{route}/"
    async with ClientSession(timeout=ClientTimeout(total=20)) as client:
        await wait_for_onboarding(client)
        owner = await owner_access_token(client)
        reader = await add_standard_user(client, owner)
        await open_session(client, reader, EMQX, allowed=False)
        wrong_role = await open_session(client, reader, READER)
        await check_status(client, url, 403, wrong_role)
        await check_status(client, url, 401)
        await check_status(client, url, 401, "invalid-session")
        denied_backend = False
        try:
            async with client.get(
                f"http://{os.environ['LAB_EMQX_IP']}:18083/",
                timeout=ClientTimeout(total=3),
                allow_redirects=False,
            ):
                pass
        except (OSError, TimeoutError):
            denied_backend = True
        assert denied_backend, "Core could reach the direct dashboard port"
        print(
            "PASS isolated Core cannot reach the backend port and denies invalid and wrong-role cookies"
        )
        await dashboard(client, url, await open_session(client, owner, EMQX))
        await rotate(client, url, await open_session(client, owner, EMQX))
        expired = await open_session(client, owner, EMQX)
        await asyncio.sleep(TTL + 1)
        await check_status(client, url, 401, expired)
        print("PASS an expired stock Core ingress session fails closed")


if __name__ == "__main__":
    asyncio.run(main())
