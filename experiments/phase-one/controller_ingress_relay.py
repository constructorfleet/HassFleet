"""Relay only the nested Swarm task's dashboard TCP port in the test lab."""

import asyncio
import re
import sys

PORT = 18083


async def pump(reader, writer):
    while chunk := await reader.read(16384):
        writer.write(chunk)
        await writer.drain()


async def relay(client_reader, client_writer, host):
    try:
        upstream_reader, upstream_writer = await asyncio.wait_for(
            asyncio.open_connection(host, PORT), timeout=5
        )
        try:
            async with asyncio.timeout(45):
                channels = (
                    asyncio.create_task(pump(client_reader, upstream_writer)),
                    asyncio.create_task(pump(upstream_reader, client_writer)),
                )
                try:
                    await asyncio.wait(channels, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for channel in channels:
                        channel.cancel()
                    await asyncio.gather(*channels, return_exceptions=True)
        finally:
            upstream_writer.close()
    except (OSError, TimeoutError):
        pass
    finally:
        client_writer.close()


async def main(host):
    if not re.fullmatch(r"hf-[a-z0-9-]{1,60}", host):
        raise ValueError("Expected the generated HassFleet task name")
    async with await asyncio.start_server(
        lambda reader, writer: relay(reader, writer, host), "0.0.0.0", PORT
    ) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
