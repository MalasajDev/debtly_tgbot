import asyncio

from bot.main import start_health_server


def test_health_server_returns_ok(monkeypatch) -> None:
    async def check() -> None:
        monkeypatch.setenv("PORT", "0")
        server = await start_health_server()
        try:
            socket = server.sockets[0]
            _, port = socket.getsockname()[:2]
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n")
            await writer.drain()
            response = await reader.read()
            writer.close()
            await writer.wait_closed()

            assert b"HTTP/1.1 200 OK" in response
            assert response.endswith(b"OK")
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(check())
