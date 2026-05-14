"""Per-portal token storage and access-token cache.

Stores HubSpot OAuth refresh tokens in Firestore, keyed by HubSpot portal
(hub_id). Each portal also gets a server-issued API key whose SHA-256 hash
is stored alongside the refresh token; MCP clients present this API key as
``Authorization: Bearer <key>`` and we look up the portal by matching the
hash. Access tokens are minted on demand from the refresh token and cached
in-process until ~60s before expiry.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any

import httpx
from google.cloud import firestore

COLLECTION = "hubspot_portals"
HUBSPOT_TOKEN_URL = "https://api.hubapi.com/oauth/v1/token"

_db: firestore.AsyncClient | None = None
_access_token_cache: dict[int, tuple[str, float]] = {}
_cache_lock = asyncio.Lock()


def db() -> firestore.AsyncClient:
    global _db
    if _db is None:
        project = os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get(
            "GCP_PROJECT"
        )
        _db = firestore.AsyncClient(project=project) if project else firestore.AsyncClient()
    return _db


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def generate_api_key() -> str:
    return f"hsmcp_{secrets.token_urlsafe(32)}"


@dataclass
class Portal:
    portal_id: int
    refresh_token: str


async def upsert_portal(
    portal_id: int, refresh_token: str, api_key: str
) -> None:
    """Persist a freshly-installed portal's refresh token and API key hash.

    Overwrites any existing record for this portal_id (re-install replaces
    the previous API key — old keys stop working).
    """
    doc_id = f"portal_{portal_id}"
    await db().collection(COLLECTION).document(doc_id).set(
        {
            "portal_id": portal_id,
            "refresh_token": refresh_token,
            "api_key_hash": hash_api_key(api_key),
            "installed_at": firestore.SERVER_TIMESTAMP,
            "last_refreshed_at": firestore.SERVER_TIMESTAMP,
        }
    )
    _access_token_cache.pop(portal_id, None)


async def get_portal_by_api_key(api_key: str) -> Portal | None:
    h = hash_api_key(api_key)
    coll = db().collection(COLLECTION)
    async for doc in coll.where("api_key_hash", "==", h).limit(1).stream():
        d = doc.to_dict() or {}
        return Portal(
            portal_id=int(d["portal_id"]),
            refresh_token=str(d["refresh_token"]),
        )
    return None


async def get_access_token(portal: Portal) -> str:
    now = time.time()
    async with _cache_lock:
        cached = _access_token_cache.get(portal.portal_id)
        if cached and cached[1] - now > 60:
            return cached[0]

    client_id = os.environ["HUBSPOT_CLIENT_ID"]
    client_secret = os.environ["HUBSPOT_CLIENT_SECRET"]

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            HUBSPOT_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": portal.refresh_token,
            },
        )
    if resp.status_code >= 400:
        raise RuntimeError(
            f"HubSpot token refresh failed: {resp.status_code} {resp.text}"
        )

    tok = resp.json()
    access_token = str(tok["access_token"])
    expires_at = now + int(tok.get("expires_in", 1800))

    new_refresh = tok.get("refresh_token")
    if new_refresh and new_refresh != portal.refresh_token:
        await db().collection(COLLECTION).document(
            f"portal_{portal.portal_id}"
        ).update(
            {
                "refresh_token": new_refresh,
                "last_refreshed_at": firestore.SERVER_TIMESTAMP,
            }
        )
        portal.refresh_token = new_refresh

    async with _cache_lock:
        _access_token_cache[portal.portal_id] = (access_token, expires_at)

    return access_token


async def fetch_hub_id(access_token: str) -> int:
    """Look up the HubSpot portal id (hub_id) that owns an access token."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(
            f"https://api.hubapi.com/oauth/v1/access-tokens/{access_token}"
        )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    return int(data["hub_id"])
