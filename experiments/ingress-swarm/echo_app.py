"""Run a private WebSocket echo app after checking its scoped lab identity."""

import os

from aiohttp import ClientSession, ClientTimeout, web


async def check_identity(_app):
    token = os.environ["SUPERVISOR_TOKEN"]
    async with (
        ClientSession(timeout=ClientTimeout(total=5)) as client,
        client.get(
            "http://supervisor:8080/addons/self/options/config",
            headers={"Authorization": f"Bearer {token}"},
        ) as response,
    ):
        response.raise_for_status()
        assert (await response.json())["data"] == {"role": "echo"}


async def echo(request):
    if request.remote != os.environ["LAB_GATEWAY_IP"]:
        raise web.HTTPForbidden
    response = web.WebSocketResponse()
    await response.prepare(request)
    async for message in response:
        if message.type == web.WSMsgType.TEXT:
            await response.send_str(message.data)
        elif message.type == web.WSMsgType.BINARY:
            await response.send_bytes(message.data)
    return response


app = web.Application()
app.on_startup.append(check_identity)
app.router.add_get("/", echo)
web.run_app(app, host="0.0.0.0", port=8081, access_log=None)
