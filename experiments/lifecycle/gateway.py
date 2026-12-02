"""Expose the pinned Core lifecycle contract over a dedicated lab bridge."""

import json
from hmac import compare_digest

import supervisor as bootstrap
from aiohttp import ClientError, ClientSession, ClientTimeout, UnixConnector, web

SLUG = "core_mosquitto"
ROOT = f"/addons/{SLUG}"
CATALOG = bootstrap.store["addons"][0]
STORE_DETAIL = {
    **CATALOG,
    "apparmor": "default",
    "auth_api": True,
    "changelog": False,
    "detached": False,
    "docker_api": False,
    "full_access": False,
    "homeassistant_api": False,
    "hassio_api": False,
    "hassio_role": "default",
    "host_network": False,
    "host_pid": False,
    "ingress": False,
    "long_description": "Pinned Mosquitto used by the Phase 0 lifecycle experiment.",
    "rating": 5,
    "signed": False,
}
INSTALLED_DETAIL = {
    **STORE_DETAIL,
    "installed": True,
    "version": CATALOG["version_latest"],
    "audio": False,
    "audio_input": None,
    "audio_output": None,
    "auto_update": False,
    "boot": "manual",
    "boot_config": "manual_only",
    "devices": [],
    "devicetree": False,
    "discovery": ["mqtt"],
    "dns": [],
    "gpio": False,
    "host_dbus": False,
    "host_ipc": False,
    "host_uts": False,
    "hostname": "core-mosquitto",
    "ingress_entry": None,
    "ingress_panel": None,
    "ingress_port": None,
    "ingress_url": None,
    "ip_address": "0.0.0.0",
    "kernel_modules": False,
    "machine": [],
    "network": None,
    "network_description": None,
    "privileged": [],
    "protected": True,
    "schema": [{"name": "require_certificate", "type": "boolean", "required": True}],
    "services": ["mqtt:provide"],
    "startup": "system",
    "stdin": False,
    "system_managed": False,
    "system_managed_config_entry": None,
    "translations": {
        "en": {
            "configuration": {
                "require_certificate": {"name": "Require client TLS certificate"}
            }
        },
    },
    "uart": False,
    "udev": False,
    "usb": False,
    "video": False,
    "watchdog": False,
    "webui": None,
}


def reply(data=None, status=200, *, message=""):
    payload = (
        {"result": "ok", "data": data if data is not None else {}}
        if status == 200
        else {"result": "error", "message": message}
    )
    return web.json_response(payload, status=status)


class BrokerError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


async def broker(verb, payload=None):
    path = f"http://broker/{verb}"
    try:
        async with ClientSession(
            connector=UnixConnector(path="/control/broker.sock"),
            timeout=ClientTimeout(total=30),
        ) as client:
            connection = (
                client.get(path)
                if verb == "status"
                else client.post(path, json=payload or {})
            )
            async with connection as response:
                if response.status != 200:
                    raise BrokerError(response.status, await response.text())
                return await response.json()
    except (ClientError, TimeoutError) as error:
        raise BrokerError(503, "Lab operator socket unavailable") from error


def can_configure(payload):
    return (
        isinstance(payload, dict)
        and set(payload) == {"require_certificate"}
        and type(payload["require_certificate"]) is bool
    )


async def dispatch(request):
    route = (request.method, request.path)
    if route not in ROUTES:
        return await bootstrap.handle(request)
    if not compare_digest(
        request.headers.get("Authorization", "").encode(), bootstrap.authorization
    ):
        return reply(status=401, message="Core bearer required")
    action = ROUTES[route]
    try:
        response = await lifecycle(request, action)
    except BrokerError as error:
        response = reply(status=error.status, message=str(error))
    except (json.JSONDecodeError, UnicodeDecodeError):
        response = reply(status=400, message="Expected JSON")
    print(request.method, request.path, response.status, flush=True)
    return response


async def lifecycle(request, action):
    if action in {"store", "installed", "info", "store_detail"}:
        status = await broker("status")
        installed = status["installed"]
        if action == "store":
            entry = {
                **CATALOG,
                "installed": installed,
                "version": CATALOG["version_latest"] if installed else None,
            }
            return reply({**bootstrap.store, "addons": [entry]})
        if action == "store_detail" or (action == "info" and not installed):
            return reply({**STORE_DETAIL, "installed": installed})
        detail = {
            **INSTALLED_DETAIL,
            "state": status.get("state"),
            "options": status.get("options"),
        }
        if action == "installed":
            return reply({"addons": [detail] if installed else []})
        return reply(detail)
    if action in {"logs", "follow"}:
        data = await broker("logs")
        return web.Response(text=data["text"], content_type="text/plain")
    if action == "boots":
        return reply({"boots": []})
    payload = await request.json()
    if action == "validate":
        valid = payload == {} or can_configure(payload)
        return reply(
            {
                "valid": valid,
                "pwned": False,
                "message": ""
                if valid
                else "Only lab require_certificate is configurable",
            },
        )
    if action == "configure":
        if (
            not isinstance(payload, dict)
            or set(payload) != {"options"}
            or not can_configure(payload["options"])
        ):
            return reply(
                status=400, message="Only lab require_certificate is configurable"
            )
        await broker("configure", payload["options"])
        return reply()
    if action == "remove":
        if payload != {"remove_config": False}:
            return reply(status=400, message="This lab preserves options until cleanup")
    elif payload != {}:
        return reply(status=400, message="Unexpected lifecycle arguments")
    await broker(action)
    return reply()


ROUTES = {
    ("GET", "/store"): "store",
    ("GET", "/addons"): "installed",
    ("GET", f"{ROOT}/info"): "info",
    ("GET", f"/store/addons/{SLUG}"): "store_detail",
    ("GET", f"{ROOT}/logs"): "logs",
    ("GET", f"{ROOT}/logs/follow"): "follow",
    ("GET", "/host/logs/boots"): "boots",
    ("POST", f"{ROOT}/install"): "install",
    ("POST", f"/store/addons/{SLUG}/install"): "install",
    ("POST", f"{ROOT}/options/validate"): "validate",
    ("POST", f"{ROOT}/options"): "configure",
    ("POST", f"{ROOT}/start"): "start",
    ("POST", f"{ROOT}/stop"): "stop",
    ("POST", f"{ROOT}/uninstall"): "remove",
}

if __name__ == "__main__":
    app = web.Application(client_max_size=4096)
    app.router.add_route("*", "/{tail:.*}", dispatch)
    web.run_app(app, host="0.0.0.0", port=8080, access_log=None)
