"""Stateless MCP transport alongside the authenticated REST API."""
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version
import sys

from starlette.requests import Request
from starlette.responses import JSONResponse

MCP_PATHS = ('/mcp', '/mcp/', '/api/mcp', '/api/mcp/')


def has_mcp_sdk():
    try:
        return sys.version_info >= (3, 11) and version('mcp').startswith('2.')
    except PackageNotFoundError:
        return False


@asynccontextmanager
async def mcp_lifespan(app):
    # Android/Termux use a separate dependency set with Pydantic 1.
    app.state.mcp_manager = None
    if not has_mcp_sdk():
        yield
        return

    from mcp.server.transport_security import TransportSecuritySettings
    from .mcp_tools import create_server

    server = create_server(app.version)
    # Studio checks the public origin before handing off to the SDK. The same
    # instance may serve loopback, a LAN address and a reverse proxy.
    server.streamable_http_app(
        stateless_http=True, json_response=True, max_request_body_size=512 * 1024,
        transport_security=TransportSecuritySettings(validate_origin=False, validate_host=False),
    )
    async with server.session_manager.run():
        app.state.mcp_manager = server.session_manager
        try:
            yield
        finally:
            app.state.mcp_manager = None


class McpEndpoint:
    async def __call__(self, scope, receive, send):
        request = Request(scope)
        origin = request.headers.getlist('origin')
        host = request.headers.getlist('host')
        manager = getattr(request.app.state, 'mcp_manager', None)
        if not getattr(request.state, 'identity', None) or request.state.identity == 'session':
            response = JSONResponse({'detail': '需要 API 密钥'}, 401)
        elif len(host) != 1 or not host[0] or (origin and (
            len(origin) != 1 or origin[0].lower() != f'{request.url.scheme}://{host[0]}'.lower()
        )):
            response = JSONResponse({'detail': '不允许跨站访问 MCP'}, 403)
        elif manager is None:
            response = JSONResponse({'detail': '当前运行环境未安装 MCP 服务依赖'}, 503)
        else:
            await manager.handle_request(scope, receive, send)
            return
        await response(scope, receive, send)


mcp_endpoint = McpEndpoint()
