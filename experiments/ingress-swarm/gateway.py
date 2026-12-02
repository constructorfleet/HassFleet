"""Bounded fixture for Core's native ingress contracts in a two-node Swarm."""

import os
import secrets
import time
from hmac import compare_digest
from ipaddress import ip_address, ip_network

import supervisor as catalog_bootstrap
from aiohttp import ClientSession, ClientTimeout, UnixConnector, web

CONTROL = ip_network("10.71.0.0/24")
APP_NETS = {"file": ip_network("10.72.0.0/24"), "echo": ip_network("10.73.0.0/24")}
APP_TOKENS = {
    role: f"Bearer {os.environ['LAB_' + role.upper() + '_TOKEN']}".encode()
    for role in APP_NETS
}
ROUTES = {
    os.environ["LAB_FILE_ROUTE"]: "file",
    os.environ["LAB_ECHO_ROUTE"]: "echo",
}
APP_OPTIONS = {
    "file": {
        "dirsfirst": False,
        "enforce_basepath": True,
        "git": False,
        "ignore_pattern": [".storage"],
        "log_level": "info",
        "ssh_keys": [],
    },
    "echo": {"role": "echo"},
}
PANELS = {
    "core_configurator": {
        "title": "File editor",
        "icon": "mdi:wrench",
        "admin": True,
        "enable": True,
    },
    "lab_echo": {
        "title": "Lab echo",
        "icon": "mdi:message",
        "admin": False,
        "enable": True,
    },
}
CORE_SOCKET = "/run/core/supervisor.sock"
SESSIONS = {}


def local_address(request):
    return ip_address(request.transport.get_extra_info("sockname")[0])


def bearer(request):
    return request.headers.get("Authorization", "").encode()


def ok(data):
    return web.json_response({"result": "ok", "data": data})


async def backend_options(request):
    candidate = bearer(request)
    for role, token in APP_TOKENS.items():
        if compare_digest(candidate, token):
            if local_address(request) not in APP_NETS[role]:
                raise web.HTTPForbidden
            return ok(APP_OPTIONS[role])
    raise web.HTTPUnauthorized


def check_core(request):
    if local_address(request) not in CONTROL:
        raise web.HTTPForbidden
    if not compare_digest(bearer(request), catalog_bootstrap.authorization):
        raise web.HTTPUnauthorized


async def core_api(request):
    check_core(request)
    if request.method == "GET" and request.path == "/ingress/panels":
        return ok({"panels": PANELS})
    return await catalog_bootstrap.handle(request)


async def lookup_user(user_id):
    try:
        async with (
            ClientSession(
                connector=UnixConnector(path=CORE_SOCKET),
                timeout=ClientTimeout(total=5),
            ) as client,
            client.ws_connect("http://localhost/api/websocket") as ws,
        ):
            if (await ws.receive_json(timeout=5)).get("type") != "auth_ok":
                raise web.HTTPBadGateway
            await ws.send_json({"id": 1, "type": "config/auth/list"})
            reply = await ws.receive_json(timeout=5)
    except (OSError, TimeoutError) as err:
        raise web.HTTPBadGateway from err
    if not reply.get("success"):
        raise web.HTTPBadGateway
    return next((user for user in reply["result"] if user["id"] == user_id), None)


async def create_session(request):
    check_core(request)
    user_id = (await request.json()).get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise web.HTTPBadRequest
    user = await lookup_user(user_id)
    if user is None or not user["is_active"]:
        raise web.HTTPForbidden
    session = secrets.token_urlsafe(24)
    SESSIONS[session] = (user_id, time.monotonic() + 60)
    return ok({"session": session})


async def ingress(request):
    if local_address(request) not in CONTROL:
        raise web.HTTPForbidden
    session = request.cookies.get("ingress_session", "")
    user_id, expiry = SESSIONS.get(session, (None, 0))
    if expiry <= time.monotonic():
        raise web.HTTPUnauthorized
    role = ROUTES.get(request.match_info["token"])
    if not role:
        raise web.HTTPServiceUnavailable
    user = await lookup_user(user_id)
    if user is None or not user["is_active"]:
        raise web.HTTPUnauthorized
    admin = user["is_owner"] or "system-admin" in user["group_ids"]
    if role == "file" and not admin:
        raise web.HTTPForbidden
    async with ClientSession(timeout=ClientTimeout(total=8)) as client:
        if role == "echo":
            return await echo_exchange(client, request)
        async with client.get(
            "http://file-editor:8099/",
            headers={"X-Ingress-Path": request.headers["X-Ingress-Path"]},
            allow_redirects=False,
        ) as response:
            return web.Response(
                status=response.status,
                body=await response.read(),
                content_type=response.content_type,
            )


async def echo_exchange(client, request):
    downstream = web.WebSocketResponse()
    if not downstream.can_prepare(request).ok:
        raise web.HTTPBadRequest
    async with client.ws_connect("http://echo-app:8081/") as upstream:
        await downstream.prepare(request)
        async for message in downstream:
            if message.type == web.WSMsgType.TEXT:
                await upstream.send_str(message.data)
                await downstream.send_str(await upstream.receive_str(timeout=5))
            elif message.type == web.WSMsgType.BINARY:
                await upstream.send_bytes(message.data)
                await downstream.send_bytes(await upstream.receive_bytes(timeout=5))
    return downstream


app = web.Application()
app.router.add_get("/addons/self/options/config", backend_options)
app.router.add_post("/ingress/session", create_session)
app.router.add_get("/ingress/{token}/", ingress)
app.router.add_route("*", "/{tail:.*}", core_api)
web.run_app(app, host="0.0.0.0", port=8080, access_log=None)
