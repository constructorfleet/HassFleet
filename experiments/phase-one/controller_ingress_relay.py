"""Relay only the approved Core or EMQX port in the test lab."""

import asyncio
import re
import sys
from ipaddress import IPv4Address, IPv4Network

PRIVATE = tuple(
    IPv4Network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


async def pump(reader, writer):
    while chunk := await reader.read(16384):
        writer.write(chunk)
        await writer.drain()


async def relay(client_reader, client_writer, host, backend_port):
    try:
        upstream_reader, upstream_writer = await asyncio.wait_for(
            asyncio.open_connection(host, backend_port), timeout=5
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


async def main(profile, host):
    if profile == "dashboard" and re.fullmatch(r"hf-[a-z0-9-]{1,60}", host):
        local_port = backend_port = 18083
    elif profile == "core" and any(IPv4Address(host) in subnet for subnet in PRIVATE):
        local_port, backend_port = 8080, 80
    else:
        raise ValueError("Expected the generated lab Core or task address")
    async with await asyncio.start_server(
        lambda reader, writer: relay(reader, writer, host, backend_port),
        "0.0.0.0",
        local_port,
    ) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
