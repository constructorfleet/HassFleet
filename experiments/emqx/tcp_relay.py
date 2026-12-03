"""Forward the one MQTT port from the synthetic LAN to its fixed app target."""

import asyncio


async def pump(reader, writer):
    while chunk := await reader.read(4096):
        writer.write(chunk)
        await writer.drain()


async def relay(client_reader, client_writer):
    try:
        broker_reader, broker_writer = await asyncio.wait_for(
            asyncio.open_connection("emqx", 1883), 5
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
    async with await asyncio.start_server(relay, "0.0.0.0", 1883) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
