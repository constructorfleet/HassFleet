"""Exercise a fresh stock Core and authenticate to the stock Matter Hub API."""

import asyncio
import base64
import json
import os
import secrets
import sys
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout
from assert_ingress import (
    CORE,
    add_standard_user,
    authenticated,
    command,
    owner_access_token,
    wait_for_onboarding,
)

ENTITY = "switch.hassfleet_matter_test"
HUB = "http://127.0.0.1:18482"
BRIDGE_PORT = 5540
OPTIONS = Path("/lab/control/hub-options.json")
PAIRING = Path("/commission/pairing.json")


def write_secret(path, data):
    with path.open("x") as file:
        file.write(json.dumps(data) + "\n")


async def core_state(client, token):
    async with client.get(
        f"{CORE}/api/states/{ENTITY}", headers={"Authorization": f"Bearer {token}"}
    ) as response:
        if response.status != 200:
            return response.status, None
        return response.status, (await response.json()).get("state")


async def prepare(client, interface):
    await wait_for_onboarding(client)
    owner = await owner_access_token(client)
    hub_token = await add_standard_user(client, owner)
    async with authenticated(client, hub_token) as ws:
        denied = await command(ws, 1, "config/auth/list")
        assert denied["success"] is False, (
            "Dedicated Hub user unexpectedly has Core admin"
        )
        registry = await command(ws, 2, "config/entity_registry/list")
        assert any(entry["entity_id"] == ENTITY for entry in registry["result"])
    for _ in range(15):
        status, state = await core_state(client, hub_token)
        if state == "off":
            break
        await asyncio.sleep(1)
    else:
        expected_codes = {"on", "off", "unknown", "unavailable"}
        raise RuntimeError(
            f"Synthetic switch did not initialize off (HTTP {status}, "
            f"state {state if state in expected_codes else 'unavailable'})"
        )
    write_secret(
        OPTIONS,
        {
            "disable_log_colors": True,
            "app_log_level": "info",
            "protocol_log_level": "warn",
            "log_level": "info",
            "mdns_network_interface": interface,
            "mdns_disable_ipv4": True,
            "mdns_strip_global_ipv6": False,
            "heap_size_mb": 384,
            "access_token": hub_token,
            "home_assistant_url": CORE,
            "allow_local_access": True,
            "local_api_password": secrets.token_urlsafe(28),
        },
    )
    print(
        "PASS stock Core exposes one synthetic switch and denies admin access to its dedicated Hub user"
    )


def hub_headers():
    options = json.loads(OPTIONS.read_text())
    credentials = "hamh:" + options["local_api_password"]
    return {"Authorization": "Basic " + base64.b64encode(credentials.encode()).decode()}


async def hub_json(client, path, *, data=None):
    async with client.request(
        "GET" if data is None else "POST",
        HUB + path,
        json=data,
        headers=hub_headers(),
        allow_redirects=False,
    ) as response:
        if response.status != 200:
            return response.status, None
        return response.status, await response.json()


async def hub_ready(client):
    for _ in range(60):
        try:
            status, health = await hub_json(client, "/api/health")
            if status == 200 and health["services"]["homeAssistant"]["connected"]:
                assert health["version"] == "2.1.0"
                return
        except (ClientError, TimeoutError):
            pass
        await asyncio.sleep(1)
    raise RuntimeError("Native Matter Hub did not connect to stock Core")


async def bridge(client):
    await hub_ready(client)
    async with client.get(
        HUB + "/api/matter/bridges", allow_redirects=False
    ) as response:
        assert response.status in {401, 403}, (
            "Unauthenticated Hub management was admitted"
        )
    status, created = await hub_json(
        client,
        "/api/matter/bridges",
        data={
            "name": "HassFleet Matter Lab",
            "port": BRIDGE_PORT,
            "filter": {
                "include": [{"type": "pattern", "value": ENTITY}],
                "exclude": [],
            },
        },
    )
    assert status == 200, ("Native bridge creation", status)
    bridge_id = created["id"]
    for _ in range(40):
        status, current = await hub_json(client, f"/api/matter/bridges/{bridge_id}")
        if status == 200 and current.get("status") == "running":
            commissioning = current["commissioning"]
            assert current["deviceCount"] == 1 and current["port"] == BRIDGE_PORT
            assert commissioning["manualPairingCode"] and commissioning["qrPairingCode"]
            write_secret(
                PAIRING, {"id": bridge_id, "port": BRIDGE_PORT, **commissioning}
            )
            print(
                "PASS native Matter Hub connects to Core and creates a one-device Matter bridge"
            )
            return
        await asyncio.sleep(1)
    raise RuntimeError("Native Matter bridge did not become ready")


async def main():
    os.umask(0o077)
    async with ClientSession(timeout=ClientTimeout(total=8)) as client:
        if sys.argv[1] == "prepare":
            await prepare(client, sys.argv[2])
        elif sys.argv[1] == "bridge":
            await bridge(client)
        elif sys.argv[1] == "state":
            options = json.loads(OPTIONS.read_text())
            _, state = await core_state(client, options["access_token"])
            assert state in {"on", "off"}
            print(state)
        else:
            raise ValueError("Unknown Matter Hub fixture action")


if __name__ == "__main__":
    asyncio.run(main())
