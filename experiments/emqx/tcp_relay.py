"""Forward only the admitted MQTT ports to their fixed app targets."""

import asyncio
import os
from contextlib import AsyncExitStack
from functools import partial


async def pump(reader, writer):
    while chunk := await reader.read(4096):
        writer.write(chunk)
        await writer.drain()


async def relay(port, client_reader, client_writer):
    try:
        broker_reader, broker_writer = await asyncio.wait_for(
            asyncio.open_connection("emqx", port), 5
        )
        try:
            async with asyncio.timeout(30):
                inbound = asyncio.create_task(pump(client_reader, broker_writer))
                outbound = asyncio.create_task(pump(broker_reader, client_writer))
                _, pending = await asyncio.wait(
                    {inbound, outbound}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
                await asyncio.gather(inbound, outbound, return_exceptions=True)
        finally:
            broker_writer.close()
    except (OSError, TimeoutError):
        pass
    finally:
        client_writer.close()


async def main():
    websocket = os.environ.get("LAB_MQTT_WEBSOCKET") == "1"
    ports = (1883, 8083) if websocket else (1883,)
    async with AsyncExitStack() as servers:
        for port in ports:
            server = await asyncio.start_server(partial(relay, port), "0.0.0.0", port)
            await servers.enter_async_context(server)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
