"""Verify native stock Core ingress backed by the running HassFleet service."""

import asyncio
import hmac
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout
from assert_ingress import (
    CLIENT_ID,
    CORE,
    add_standard_user,
    authenticated,
    command,
    exchange,
    get_json,
    owner_access_token,
    wait_for_onboarding,
)
from dashboard_scram import scram_proof
from ingress_assert import check_status, cookies, dashboard, login, open_session

APP = "a0d7b954_emqx"


async def onboard_browser_owner(client, password):
    async with client.post(
        CORE + "/api/onboarding/users",
        json={
            "name": "Ingress lab owner",
            "username": "ingress-lab",
            "password": password,
            "client_id": CLIENT_ID,
            "language": "en",
        },
    ) as response:
        code = (await get_json(response, "user onboarding"))["auth_code"]
    owner = await exchange(client, code)
    headers = {"Authorization": "Bearer " + owner}
    for step in ("core_config", "analytics", "integration"):
        body = (
            {"client_id": CLIENT_ID, "redirect_uri": CORE + "/"}
            if step == "integration"
            else {}
        )
        async with client.post(
            CORE + "/api/onboarding/" + step,
            json=body,
            headers=headers,
        ) as response:
            await get_json(response, "onboarding step " + step)
    return owner


async def dashboard_overview(client, url, session):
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
        assert response.status == 204, ("Dashboard password rotation", response.status)
    await login(client, url, session, default, 401)

    user = "admin"
    nonce = secrets.token_urlsafe(24)
    async with client.post(
        url + "api/v5/login/challenge",
        cookies=cookies(session),
        json={"username": user, "client_nonce": nonce},
    ) as response:
        challenge = await get_json(response, "dashboard SCRAM challenge")
    combined, proof, signature = scram_proof(user, password, nonce, challenge)
    async with client.post(
        url + "api/v5/login/verify",
        cookies=cookies(session),
        json={
            "challenge_id": challenge["challenge_id"],
            "combined_nonce": combined,
            "client_proof": proof,
        },
    ) as response:
        verified = await get_json(response, "dashboard SCRAM proof")
    assert hmac.compare_digest(verified["server_signature"], signature)
    await check_status(client, url + "api/v5/sso/running", 200, session)
    await check_status(client, url + "api/v5/features", 401, session)
    for path in (
        "features",
        "monitor_current",
        "monitor?latest=300",
        "metrics?aggregate=true",
        "nodes",
        "stats",
    ):
        async with client.get(
            url + "api/v5/" + path,
            cookies=cookies(session),
            headers={"Authorization": "Bearer " + verified["token"]},
            allow_redirects=False,
        ) as response:
            assert isinstance(
                await get_json(response, "dashboard Overview " + path), (dict, list)
            )
    print(
        "PASS stock EMQX password rotation, authenticated SCRAM and Overview reads via Core ingress"
    )
    return password


async def delegated_admin(client, owner):
    username = "disposable-ingress-admin"
    password = secrets.token_urlsafe(24)
    async with authenticated(client, owner) as ws:
        created = await command(
            ws,
            1,
            "config/auth/create",
            name="Temporary ingress admin",
            group_ids=["system-admin"],
        )
        assert created.get("success") is True
        user_id = created["result"]["user"]["id"]
        linked = await command(
            ws,
            2,
            "config/auth_provider/homeassistant/create",
            user_id=user_id,
            username=username,
            password=password,
        )
        assert linked.get("success") is True
    async with client.post(
        CORE + "/auth/login_flow",
        json={
            "client_id": CLIENT_ID,
            "redirect_uri": CORE + "/?auth_callback=1",
            "handler": ["homeassistant", None],
        },
    ) as response:
        flow = (await get_json(response, "start disposable admin login"))["flow_id"]
    async with client.post(
        CORE + "/auth/login_flow/" + flow,
        json={"client_id": CLIENT_ID, "username": username, "password": password},
    ) as response:
        code = (await get_json(response, "disposable admin login"))["result"]
    return user_id, await exchange(client, code)


async def revoke(client, owner, url):
    user_id, admin = await delegated_admin(client, owner)
    session = await open_session(client, admin, APP)
    await check_status(client, url, 200, session)
    async with authenticated(client, owner) as ws:
        deleted = await command(ws, 1, "config/auth/delete", user_id=user_id)
        assert deleted.get("success") is True
        denied = await command(
            ws, 2, "supervisor/ingress/validate_session", session=session
        )
        assert denied.get("success") is False
    await check_status(client, url, 403, session)
    print("PASS stock Core removal revokes an active HassFleet ingress session")


async def main():
    async with ClientSession(timeout=ClientTimeout(total=20)) as client:
        await wait_for_onboarding(client)
        browser_password = None
        if os.environ["LAB_BROWSER"] == "1":
            browser_password = secrets.token_urlsafe(24)
            owner = await onboard_browser_owner(client, browser_password)
        else:
            owner = await owner_access_token(client)
        reader = await add_standard_user(client, owner)
        async with authenticated(client, owner) as ws:
            received = await command(ws, 1, "supervisor/ingress/info", slug=APP)
            assert received.get("success") is True, "No native Core ingress info"
            path = received["result"]["ingress_url"]
        parts = urlsplit(path)
        assert not parts.netloc and parts.path.startswith("/api/hassio_ingress/")
        assert not parts.query and not parts.fragment
        url = CORE + parts.path.rstrip("/") + "/"

        await open_session(client, reader, APP, allowed=False)
        await check_status(client, url, 401)
        await check_status(client, url, 401, "invalid-session")
        try:
            async with client.get(
                os.environ["LAB_DIRECT_DASHBOARD"],
                timeout=ClientTimeout(total=2),
                allow_redirects=False,
            ):
                raise AssertionError("Core reached the direct nested dashboard relay")
        except (OSError, TimeoutError):
            pass
        print(
            "PASS stock Core rejects non-admin, missing and invalid sessions and has no direct dashboard route"
        )

        session = await open_session(client, owner, APP)
        async with authenticated(client, owner) as ws:
            valid = await command(
                ws, 1, "supervisor/ingress/validate_session", session=session
            )
            assert valid.get("success") is True
        await dashboard(client, url, session)
        password = await dashboard_overview(client, url, session)
        await revoke(client, owner, url)
        await check_status(client, url, 200, session)
        if browser_password is not None:
            result = Path("/run/lab-ingress-browser.json")
            with os.fdopen(
                os.open(result, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
            ) as stream:
                json.dump(
                    {
                        "path": urlsplit(url).path,
                        "core_password": browser_password,
                        "password": password,
                    },
                    stream,
                )


if __name__ == "__main__":
    asyncio.run(main())
