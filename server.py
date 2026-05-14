"""HubSpot multi-tenant MCP server (Streamable HTTP) for Cloud Run.

Composition root:
    - registers OAuth and landing-page routes on the FastMCP app
    - wraps the resulting Starlette app with a Bearer-API-key auth
      middleware that gates the /mcp endpoint
    - runs uvicorn on $PORT
"""

from __future__ import annotations

import os

import uvicorn
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

import oauth
import tokens
from hubspot_tools import current_portal, mcp


@mcp.custom_route("/", methods=["GET"])
async def index_route(request: Request) -> Response:
    return await oauth.index(request)


@mcp.custom_route("/oauth/install", methods=["GET"])
async def install_route(request: Request) -> Response:
    return await oauth.oauth_install(request)


@mcp.custom_route("/oauth/callback", methods=["GET"])
async def callback_route(request: Request) -> Response:
    return await oauth.oauth_callback(request)


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(request: Request) -> Response:
    return JSONResponse({"ok": True})


class PortalAuthMiddleware(BaseHTTPMiddleware):
    """Validate Bearer API key on /mcp and bind the portal to ContextVar."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path.rstrip("/") or "/"
        if path != "/mcp":
            return await call_next(request)

        auth_header = request.headers.get("Authorization", "")
        if not auth_header.lower().startswith("bearer "):
            return JSONResponse(
                {
                    "error": "missing_authorization",
                    "message": (
                        "Send 'Authorization: Bearer <api_key>'. Get an API "
                        "key by installing this MCP at /oauth/install."
                    ),
                },
                status_code=401,
            )
        api_key = auth_header[7:].strip()
        portal = await tokens.get_portal_by_api_key(api_key)
        if portal is None:
            return JSONResponse(
                {"error": "invalid_api_key"}, status_code=401
            )

        ctx_token = current_portal.set(portal)
        try:
            return await call_next(request)
        finally:
            current_portal.reset(ctx_token)


def build_app():
    app = mcp.streamable_http_app()
    app.add_middleware(PortalAuthMiddleware)
    return app


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(
        build_app(),
        host="0.0.0.0",
        port=port,
        # Cloud Run terminates TLS upstream and forwards plain HTTP. Trust
        # the X-Forwarded-Proto / X-Forwarded-For headers it injects so
        # request.url.scheme reports "https" instead of "http".
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


if __name__ == "__main__":
    main()
