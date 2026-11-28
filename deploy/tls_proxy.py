"""Small TLS transport proxy; forwards HTTP/WebSocket bytes without rewriting Host."""
import asyncio
import os
import ssl


async def relay(reader, writer):
    while data := await reader.read(32768):
        writer.write(data)
        await writer.drain()


async def handle(reader, writer):
    upstream = None
    tasks = []
    try:
        source, upstream = await asyncio.wait_for(asyncio.open_connection(
            os.getenv('UPSTREAM_HOST', 'radio'), int(os.getenv('UPSTREAM_PORT', '8787'))), 5)
        tasks = [asyncio.create_task(relay(reader, upstream)),
                 asyncio.create_task(relay(source, writer))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (OSError, asyncio.TimeoutError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for connection in (upstream, writer):
            if connection:
                connection.close()
                try:
                    await connection.wait_closed()
                except OSError:
                    pass


async def main():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain('/tls/server.crt', '/tls/server.key')
    server = await asyncio.start_server(handle, '0.0.0.0', 8788, ssl=context,
                                        ssl_handshake_timeout=10)
    async with server:
        await server.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())
