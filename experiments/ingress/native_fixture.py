"""Narrow ingress fixture for the stock Core HTTP proxy experiment."""

import os
import secrets
import time
from hmac import compare_digest

import supervisor as catalog_bootstrap
from aiohttp import ClientSession, ClientTimeout, web

APP_CREDENTIAL = f"Bearer {os.environ['LAB_APP_TOKEN']}".encode()
ROUTE_TOKEN = os.environ["LAB_ROUTE_TOKEN"]
SESSIONS = {}
APP_OPTIONS = {
    "dirsfirst": False,
    "enforce_basepath": True,
    "git": False,
    "ignore_pattern": [".storage"],
    "log_level": "info",
    "ssh_keys": [],
}


async def backend_options(request):
    candidate = request.headers.get("Authorization", "").encode()
    if not compare_digest(candidate, APP_CREDENTIAL):
        raise web.HTTPUnauthorized
    return web.json_response({"result": "ok", "data": APP_OPTIONS})


async def create_session(request):
    candidate = request.headers.get("Authorization", "").encode()
    if not compare_digest(candidate, catalog_bootstrap.authorization):
        raise web.HTTPUnauthorized
    user_id = (await request.json()).get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise web.HTTPBadRequest
    session = secrets.token_urlsafe(24)
    SESSIONS[session] = time.monotonic() + 60
    return web.json_response({"result": "ok", "data": {"session": session}})


async def serve_file_editor(request):
    session = request.cookies.get("ingress_session", "")
    if SESSIONS.get(session, 0) <= time.monotonic():
        raise web.HTTPUnauthorized
    if request.match_info["token"] != ROUTE_TOKEN:
        raise web.HTTPNotFound
    async with (
        ClientSession(timeout=ClientTimeout(total=8)) as client,
        client.get(
            "http://file-editor:8099/",
            headers={"X-Ingress-Path": request.headers["X-Ingress-Path"]},
            allow_redirects=False,
        ) as response,
    ):
        return web.Response(
            status=response.status,
            body=await response.read(),
            content_type=response.content_type,
        )


app = web.Application()
app.router.add_get("/addons/self/options/config", backend_options)
app.router.add_post("/ingress/session", create_session)
app.router.add_get("/ingress/{token}/", serve_file_editor)
app.router.add_route("*", "/{tail:.*}", catalog_bootstrap.handle)
web.run_app(app, host="0.0.0.0", port=8080, access_log=None)
