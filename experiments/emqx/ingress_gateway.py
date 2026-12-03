"""Lab relay exposing only a pinned backend's ingress routes."""

import os
import re
import secrets
import time
from hmac import compare_digest
from ipaddress import ip_address, ip_network

import supervisor as bootstrap
from aiohttp import ClientSession, ClientTimeout, UnixConnector, web

CONTROL = ip_network(os.environ["LAB_CONTROL_NET"])
BACKEND = ip_network(os.environ["LAB_BACKEND_NET"])
APP_TOKEN = f"Bearer {os.environ['LAB_APP_TOKEN']}".encode()
ROUTE = os.environ["LAB_EMQX_ROUTE"]
CORE_SOCKET = "/run/core/supervisor.sock"
DASHBOARD = "http://emqx:18083"
SESSION_TTL = 30
SESSIONS = {}
PANELS = {
    "local_emqx": {"title": "EMQX", "icon": "mdi:pipe", "admin": True, "enable": True},
    "lab_reader": {
        "title": "Lab reader",
        "icon": "mdi:message",
        "admin": False,
        "enable": True,
    },
}


def ok(data):
    return web.json_response({"result": "ok", "data": data})


def control_peer(request):
    if ip_address(request.remote) not in CONTROL:
        raise web.HTTPForbidden


def core_peer(request):
    control_peer(request)
    candidate = request.headers.get("Authorization", "").encode()
    if not compare_digest(candidate, bootstrap.authorization):
        raise web.HTTPUnauthorized


async def core_api(request):
    if ip_address(request.remote) in BACKEND:
        if not compare_digest(
            request.headers.get("Authorization", "").encode(), APP_TOKEN
        ):
            raise web.HTTPUnauthorized
        options = {
            "/addons/self/options/config": {"env_vars": [], "log_level": "info"},
            "/addons/self/info": {
                "name": "EMQX",
                "version": "0.10.1",
                "slug": "local_emqx",
            },
            "/info": {"hostname": "emqx-lab", "timezone": "UTC"},
        }
        if request.method == "GET" and request.path in options:
            return ok(options[request.path])
        raise web.HTTPForbidden
    core_peer(request)
    if request.method == "GET" and request.path == "/ingress/panels":
        return ok({"panels": PANELS})
    return await bootstrap.handle(request)


async def active_user(user_id):
    async with (
        ClientSession(
            connector=UnixConnector(path=CORE_SOCKET), timeout=ClientTimeout(total=5)
        ) as client,
        client.ws_connect("http://localhost/api/websocket") as ws,
    ):
        if (await ws.receive_json(timeout=5)).get("type") != "auth_ok":
            raise web.HTTPBadGateway
        await ws.send_json({"id": 1, "type": "config/auth/list"})
        reply = await ws.receive_json(timeout=5)
    if not reply.get("success"):
        raise web.HTTPBadGateway
    return next(
        (
            user
            for user in reply["result"]
            if user["id"] == user_id and user["is_active"]
        ),
        None,
    )


async def create_session(request):
    core_peer(request)
    user_id = (await request.json()).get("user_id")
    if not isinstance(user_id, str) or not await active_user(user_id):
        raise web.HTTPForbidden
    now = time.monotonic()
    for session, (_, expiry) in list(SESSIONS.items()):
        if expiry <= now:
            del SESSIONS[session]
    session = secrets.token_urlsafe(24)
    SESSIONS[session] = (user_id, now + SESSION_TTL)
    return ok({"session": session})


def dashboard_path(method, path):
    if method in {"GET", "HEAD"} and (
        path in {"", "api/v5/nodes", "api/v5/status"}
        or re.fullmatch(r"[A-Za-z0-9_./-]+\.(?:js|css|ico|svg|png|woff2?)", path)
    ):
        return
    if method == "POST" and path in {"api/v5/login", "api/v5/users/admin/change_pwd"}:
        return
    raise web.HTTPNotFound


async def ingress(request):
    control_peer(request)
    if request.match_info["token"] != ROUTE:
        raise web.HTTPNotFound
    session = request.cookies.get("ingress_session", "")
    user_id, expiry = SESSIONS.get(session, (None, 0))
    if expiry <= time.monotonic():
        raise web.HTTPUnauthorized
    user = await active_user(user_id)
    if not user or not (user["is_owner"] or "system-admin" in user["group_ids"]):
        raise web.HTTPForbidden
    path = request.match_info["path"]
    dashboard_path(request.method, path)
    if any(segment in {".", ".."} for segment in path.split("/")):
        raise web.HTTPNotFound
    headers = {
        name: request.headers[name]
        for name in ("Authorization", "Content-Type", "X-Ingress-Path")
        if name in request.headers
    }
    async with (
        ClientSession(timeout=ClientTimeout(total=15)) as client,
        client.request(
            request.method,
            f"{DASHBOARD}/{path}",
            params=request.query,
            headers=headers,
            data=await request.read() if request.can_read_body else None,
            allow_redirects=False,
        ) as upstream,
    ):
        response_headers = {}
        if content_type := upstream.headers.get("Content-Type"):
            response_headers["Content-Type"] = content_type
        if upstream.status == 204 or request.method == "HEAD":
            return web.Response(status=upstream.status, headers=response_headers)
        response = web.StreamResponse(status=upstream.status, headers=response_headers)
        await response.prepare(request)
        async for chunk in upstream.content.iter_chunked(65536):
            await response.write(chunk)
        return response


if __name__ == "__main__":
    app = web.Application(client_max_size=64 * 1024)
    app.router.add_post("/ingress/session", create_session)
    app.router.add_route("*", "/ingress/{token}/{path:.*}", ingress)
    app.router.add_route("*", "/{tail:.*}", core_api)
    web.run_app(app, host="0.0.0.0", port=8080, access_log=None)
