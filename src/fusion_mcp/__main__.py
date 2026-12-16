import asyncio
import hmac
from contextlib import asynccontextmanager

import uvicorn
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from .config import secret, settings
from .server import create


def http_app(cfg, server, engine):
    address = f"127.0.0.1:{cfg.http_port}"
    token = "Bearer " + secret("http")
    manager = StreamableHTTPSessionManager(
        app=server,
        security_settings=TransportSecuritySettings(
            allowed_hosts=[address], allowed_origins=["http://" + address]
        ),
    )

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with manager.run():
                yield
        finally:
            await engine.close()

    class Endpoint:
        async def __call__(self, scope, receive, send):
            headers = Headers(scope=scope)
            if (
                headers.get("host") != address
                or headers.get("origin") not in (None, "http://" + address)
                or not hmac.compare_digest(
                    headers.get("authorization", "").encode(), token.encode()
                )
            ):
                return await PlainTextResponse("Forbidden", 403)(scope, receive, send)
            await manager.handle_request(scope, receive, send)

    return Starlette(
        routes=[Route("/mcp", Endpoint(), methods=["GET", "POST", "DELETE"])],
        lifespan=lifespan,
    )


async def main():
    cfg = settings()
    server, engine = create(cfg)
    if cfg.transport == "http":
        await uvicorn.Server(
            uvicorn.Config(
                http_app(cfg, server, engine),
                host="127.0.0.1",
                port=cfg.http_port,
                access_log=False,
                proxy_headers=False,
            )
        ).serve()
    else:
        try:
            async with stdio_server() as (r, w):
                await server.run(r, w, server.create_initialization_options())
        finally:
            await engine.close()


if __name__ == "__main__":
    asyncio.run(main())
