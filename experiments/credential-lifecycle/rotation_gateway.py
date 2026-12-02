"""Scoped gateway extension for Phase 0 lifecycle and fixed asset assertions."""

from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, ClientTimeout, web
from authority import SESSION_TTL, SessionAuthority, TokenAuthority

# Import the earlier lab fixture's wire helpers without starting its listener.
with patch.object(web, "run_app"):
    import gateway as previous

TOKENS = TokenAuthority(Path("/lab-authority/tokens.json"))
SESSIONS = SessionAuthority(SESSION_TTL)
FILE_ASSETS = {
    "style.css": "http://file-editor:8099/style.css",
    "jquery-3.6.0.min.js": "http://file-editor:8099/jquery-3.6.0.min.js",
}


async def backend_options(request):
    supplied = request.headers.get("Authorization", "")
    if not supplied:
        raise web.HTTPUnauthorized
    role = TOKENS.principal(supplied)
    if role is None or previous.local_address(request) not in previous.APP_NETS[role]:
        raise web.HTTPForbidden
    return previous.ok(previous.APP_OPTIONS[role])


async def get_session_user(session):
    user_id = SESSIONS.user(session)
    if user_id is None:
        raise web.HTTPUnauthorized
    user = await previous.lookup_user(user_id)
    if not user or not user["is_active"]:
        SESSIONS.revoke(session)
        raise web.HTTPUnauthorized
    return user


async def create_session(request):
    previous.check_core(request)
    user_id = (await request.json()).get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise web.HTTPBadRequest
    user = await previous.lookup_user(user_id)
    if user is None or not user["is_active"]:
        raise web.HTTPForbidden
    return previous.ok({"session": SESSIONS.issue(user_id)})


async def validate_session(request):
    previous.check_core(request)
    session = (await request.json()).get("session")
    if not isinstance(session, str):
        raise web.HTTPBadRequest
    await get_session_user(session)
    return previous.ok({})


async def ingress(request):
    if previous.local_address(request) not in previous.CONTROL:
        raise web.HTTPForbidden
    user = await get_session_user(request.cookies.get("ingress_session", ""))
    role = previous.ROUTES.get(request.match_info["token"])
    asset = request.match_info["asset"]
    if role not in {"file", "echo"}:
        raise web.HTTPServiceUnavailable
    if role == "file" and not (user["is_owner"] or "system-admin" in user["group_ids"]):
        raise web.HTTPForbidden
    async with ClientSession(timeout=ClientTimeout(total=8)) as client:
        if role == "echo" and not asset:
            return await previous.echo_exchange(client, request)
        if role != "file" or asset not in FILE_ASSETS:
            raise web.HTTPNotFound
        async with client.get(FILE_ASSETS[asset], allow_redirects=False) as response:
            return web.Response(
                status=response.status,
                body=await response.read(),
                content_type=response.content_type,
            )


app = web.Application()
app.router.add_get("/addons/self/options/config", backend_options)
app.router.add_post("/ingress/session", create_session)
app.router.add_post("/ingress/validate_session", validate_session)
app.router.add_get("/ingress/{token}/{asset:.*}", ingress)
app.router.add_route("*", "/{tail:.*}", previous.core_api)
web.run_app(app, host="0.0.0.0", port=8080, access_log=None)
