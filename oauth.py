"""HubSpot OAuth install / callback handlers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

import tokens

SCOPES = [
    "oauth",
    "crm.objects.contacts.read",
    "crm.objects.contacts.write",
    "crm.objects.companies.read",
    "crm.objects.companies.write",
    "crm.objects.deals.read",
    "crm.objects.deals.write",
    "crm.objects.owners.read",
    "crm.schemas.contacts.read",
    "crm.schemas.companies.read",
    "crm.schemas.deals.read",
]

STATE_TTL_SECONDS = 600
HUBSPOT_AUTHORIZE_URL = "https://app.hubspot.com/oauth/authorize"
HUBSPOT_TOKEN_URL = "https://api.hubapi.com/oauth/v1/token"


def _state_secret() -> bytes:
    return os.environ["OAUTH_STATE_SECRET"].encode()


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64u_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign_state(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    sig = hmac.new(_state_secret(), raw, hashlib.sha256).digest()
    return f"{_b64u(raw)}.{_b64u(sig)}"


def _verify_state(state: str) -> dict[str, Any] | None:
    try:
        raw_b64, sig_b64 = state.split(".", 1)
        raw = _b64u_decode(raw_b64)
        sig = _b64u_decode(sig_b64)
        expected = hmac.new(_state_secret(), raw, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(raw)
        if time.time() - payload.get("ts", 0) > STATE_TTL_SECONDS:
            return None
        return payload
    except Exception:
        return None


def _origin(request: Request) -> str:
    """Resolve the externally-visible origin of this request.

    Cloud Run terminates TLS at the load balancer and forwards plain HTTP
    to the container, so ``request.url.scheme`` is ``http`` even though
    the original request was ``https``. The proxy injects the original
    scheme/host via ``X-Forwarded-Proto`` / ``X-Forwarded-Host`` headers;
    we honor those when present.
    """
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.url.netloc)
    return f"{scheme}://{host}"


def _redirect_uri(request: Request) -> str:
    explicit = os.environ.get("OAUTH_REDIRECT_URI")
    if explicit:
        return explicit
    return f"{_origin(request)}/oauth/callback"


def _service_origin(request: Request) -> str:
    return _origin(request)


async def index(request: Request) -> Response:
    return HTMLResponse(
        f"""<!doctype html>
<html><head><meta charset="utf-8"><title>HubSpot MCP</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;max-width:680px;margin:60px auto;padding:0 24px;color:#1f2937;line-height:1.55}}
h1{{margin-top:0}}
a.btn{{display:inline-block;background:#ff7a59;color:#fff;padding:12px 24px;border-radius:6px;text-decoration:none;font-weight:600}}
a.btn:hover{{background:#ff5c33}}
code{{background:#f3f4f6;padding:2px 6px;border-radius:4px;font-size:0.9em}}
</style></head>
<body>
<h1>HubSpot MCP</h1>
<p>Multi-tenant Model Context Protocol server for the HubSpot CRM. Install
this app on your HubSpot account to receive a server-issued API key. Use
that key with any MCP-compatible client (Claude Desktop, Claude Code,
ChatGPT, etc.) to read and write your CRM through standardized tools.</p>
<p><a class="btn" href="/oauth/install">Install on HubSpot</a></p>
<p>MCP endpoint: <code>POST {_service_origin(request)}/mcp</code><br>
Header: <code>Authorization: Bearer &lt;your-api-key&gt;</code></p>
</body></html>
"""
    )


async def oauth_install(request: Request) -> Response:
    client_id = os.environ["HUBSPOT_CLIENT_ID"]
    state = _sign_state(
        {"nonce": secrets.token_urlsafe(16), "ts": int(time.time())}
    )
    params = {
        "client_id": client_id,
        "redirect_uri": _redirect_uri(request),
        "scope": " ".join(SCOPES),
        "state": state,
    }
    return RedirectResponse(f"{HUBSPOT_AUTHORIZE_URL}?{urlencode(params)}")


async def oauth_callback(request: Request) -> Response:
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    error = request.query_params.get("error")

    if error:
        return HTMLResponse(
            f"<h1>OAuth error</h1><pre>{html.escape(error)}</pre>",
            status_code=400,
        )
    if not code or not state:
        return HTMLResponse(
            "<h1>Missing code or state</h1>", status_code=400
        )
    if not _verify_state(state):
        return HTMLResponse(
            "<h1>Invalid or expired state</h1>", status_code=400
        )

    client_id = os.environ["HUBSPOT_CLIENT_ID"]
    client_secret = os.environ["HUBSPOT_CLIENT_SECRET"]

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            HUBSPOT_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": _redirect_uri(request),
                "code": code,
            },
        )
    if resp.status_code >= 400:
        return HTMLResponse(
            f"<h1>Token exchange failed</h1><pre>{html.escape(str(resp.status_code))} "
            f"{html.escape(resp.text)}</pre>",
            status_code=502,
        )
    tok = resp.json()
    refresh_token = str(tok["refresh_token"])
    access_token = str(tok["access_token"])

    try:
        portal_id = await tokens.fetch_hub_id(access_token)
    except httpx.HTTPError as e:
        return HTMLResponse(
            f"<h1>Failed to fetch portal info</h1><pre>{html.escape(str(e))}</pre>",
            status_code=502,
        )

    api_key = tokens.generate_api_key()
    await tokens.upsert_portal(portal_id, refresh_token, api_key)

    origin = _service_origin(request)
    cfg = json.dumps(
        {
            "mcpServers": {
                "hubspot": {
                    "command": "npx",
                    "args": [
                        "-y",
                        "mcp-remote@latest",
                        f"{origin}/mcp",
                        "--header",
                        f"Authorization: Bearer {api_key}",
                    ],
                }
            }
        },
        indent=2,
    )

    return HTMLResponse(
        f"""<!doctype html>
<html><head><meta charset="utf-8"><title>HubSpot MCP — installed</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;max-width:760px;margin:60px auto;padding:0 24px;color:#1f2937;line-height:1.55}}
.warn{{background:#fff8e1;border:1px solid #f0c040;padding:14px 18px;border-radius:6px;margin:20px 0}}
code{{background:#f3f4f6;padding:2px 6px;border-radius:4px}}
pre{{background:#0f172a;color:#e2e8f0;padding:14px 18px;border-radius:8px;overflow-x:auto;font-size:0.85em}}
h1{{margin-top:0}}
</style></head>
<body>
<h1>✅ Installed</h1>
<p>HubSpot Portal ID: <code>{portal_id}</code></p>
<div class="warn">
<strong>Save this API key now.</strong> It is shown only once. Treat it like
a password — anyone with this key can read/write your HubSpot CRM through
this server.
<pre>{html.escape(api_key)}</pre>
</div>
<h2>MCP client config</h2>
<p>Drop this into your Claude Desktop / Claude Code MCP config:</p>
<pre>{html.escape(cfg)}</pre>
<p>If your client supports remote MCP natively (HTTP), point it at
<code>{origin}/mcp</code> with the same Authorization header.</p>
</body></html>
"""
    )
