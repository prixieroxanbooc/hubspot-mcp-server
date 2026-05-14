"""HubSpot CRM MCP tools.

The actual API surface exposed to MCP clients. Per-request portal context
is provided through the ``current_portal`` ContextVar, set by the auth
middleware in ``server.py`` after validating the bearer API key.
"""

from __future__ import annotations

import os
from contextvars import ContextVar
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

import tokens

HUBSPOT_BASE_URL = "https://api.hubapi.com"
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)

current_portal: ContextVar[tokens.Portal | None] = ContextVar(
    "current_portal", default=None
)

mcp = FastMCP(
    name="hubspot",
    instructions=(
        "Tools to read and write HubSpot CRM objects (contacts, companies, "
        "deals, tickets), search them, manage associations, and add notes. "
        "All writes call the live HubSpot account that authorized this MCP "
        "server — confirm intent with the user before mutating data."
    ),
    host="0.0.0.0",
    port=int(os.environ.get("PORT", "8080")),
    streamable_http_path="/mcp",
    stateless_http=True,
    json_response=True,
)


async def _request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    portal = current_portal.get()
    if portal is None:
        return {
            "error": True,
            "message": (
                "No HubSpot portal authenticated for this request. The MCP "
                "client must send 'Authorization: Bearer <api_key>' obtained "
                "after installing the app at /oauth/install."
            ),
        }
    try:
        access_token = await tokens.get_access_token(portal)
    except RuntimeError as e:
        return {"error": True, "message": str(e)}

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    url = f"{HUBSPOT_BASE_URL}{path}"
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        resp = await client.request(
            method, url, headers=headers, params=params, json=json
        )
    if resp.status_code >= 400:
        try:
            detail = resp.json()
        except Exception:
            detail = {"raw": resp.text}
        return {"error": True, "status": resp.status_code, "detail": detail}
    if resp.status_code == 204 or not resp.content:
        return {"ok": True}
    return resp.json()


# ---------- Contacts ----------

@mcp.tool()
async def search_contacts(
    query: str = "",
    limit: int = 20,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    """Search HubSpot contacts by free-text query (matches name, email, phone, company).

    Args:
        query: Free-text search string. Empty string returns recent contacts.
        limit: Max results (1-100).
        properties: Extra contact properties to include.
    """
    body: dict[str, Any] = {
        "limit": max(1, min(limit, 100)),
        "properties": properties
        or ["firstname", "lastname", "email", "phone", "company", "lifecyclestage"],
    }
    if query:
        body["query"] = query
    return await _request("POST", "/crm/v3/objects/contacts/search", json=body)


@mcp.tool()
async def get_contact(
    contact_id: str,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    """Get a single contact by HubSpot contact ID."""
    params = {
        "properties": ",".join(
            properties
            or [
                "firstname",
                "lastname",
                "email",
                "phone",
                "company",
                "lifecyclestage",
                "createdate",
                "lastmodifieddate",
            ]
        )
    }
    return await _request("GET", f"/crm/v3/objects/contacts/{contact_id}", params=params)


@mcp.tool()
async def create_contact(properties: dict[str, Any]) -> dict[str, Any]:
    """Create a new contact. Common props: email, firstname, lastname, phone, company."""
    return await _request(
        "POST", "/crm/v3/objects/contacts", json={"properties": properties}
    )


@mcp.tool()
async def update_contact(
    contact_id: str, properties: dict[str, Any]
) -> dict[str, Any]:
    """Update properties on an existing contact."""
    return await _request(
        "PATCH",
        f"/crm/v3/objects/contacts/{contact_id}",
        json={"properties": properties},
    )


# ---------- Companies ----------

@mcp.tool()
async def search_companies(
    query: str = "",
    limit: int = 20,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    """Search HubSpot companies by free-text query."""
    body: dict[str, Any] = {
        "limit": max(1, min(limit, 100)),
        "properties": properties
        or ["name", "domain", "industry", "city", "country", "lifecyclestage"],
    }
    if query:
        body["query"] = query
    return await _request("POST", "/crm/v3/objects/companies/search", json=body)


@mcp.tool()
async def get_company(
    company_id: str,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    """Get a single company by ID."""
    params = {
        "properties": ",".join(
            properties
            or ["name", "domain", "industry", "city", "country", "lifecyclestage"]
        )
    }
    return await _request("GET", f"/crm/v3/objects/companies/{company_id}", params=params)


@mcp.tool()
async def create_company(properties: dict[str, Any]) -> dict[str, Any]:
    """Create a new company. Common props: name, domain, industry."""
    return await _request(
        "POST", "/crm/v3/objects/companies", json={"properties": properties}
    )


@mcp.tool()
async def update_company(
    company_id: str, properties: dict[str, Any]
) -> dict[str, Any]:
    """Update properties on an existing company."""
    return await _request(
        "PATCH",
        f"/crm/v3/objects/companies/{company_id}",
        json={"properties": properties},
    )


# ---------- Deals ----------

@mcp.tool()
async def search_deals(
    query: str = "",
    limit: int = 20,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    """Search HubSpot deals by free-text query."""
    body: dict[str, Any] = {
        "limit": max(1, min(limit, 100)),
        "properties": properties
        or ["dealname", "amount", "dealstage", "pipeline", "closedate"],
    }
    if query:
        body["query"] = query
    return await _request("POST", "/crm/v3/objects/deals/search", json=body)


@mcp.tool()
async def get_deal(
    deal_id: str,
    properties: list[str] | None = None,
) -> dict[str, Any]:
    """Get a single deal by ID."""
    params = {
        "properties": ",".join(
            properties
            or ["dealname", "amount", "dealstage", "pipeline", "closedate"]
        )
    }
    return await _request("GET", f"/crm/v3/objects/deals/{deal_id}", params=params)


@mcp.tool()
async def create_deal(properties: dict[str, Any]) -> dict[str, Any]:
    """Create a new deal. Common props: dealname, amount, dealstage, pipeline."""
    return await _request(
        "POST", "/crm/v3/objects/deals", json={"properties": properties}
    )


@mcp.tool()
async def update_deal(deal_id: str, properties: dict[str, Any]) -> dict[str, Any]:
    """Update properties on an existing deal."""
    return await _request(
        "PATCH",
        f"/crm/v3/objects/deals/{deal_id}",
        json={"properties": properties},
    )


# ---------- Associations ----------

@mcp.tool()
async def list_associations(
    from_object_type: str,
    from_object_id: str,
    to_object_type: str,
) -> dict[str, Any]:
    """List associations from an object to another object type.

    Args:
        from_object_type: e.g. "contacts", "companies", "deals", "tickets".
        from_object_id: ID of the source object.
        to_object_type: e.g. "contacts", "companies", "deals", "tickets", "notes".
    """
    return await _request(
        "GET",
        f"/crm/v4/objects/{from_object_type}/{from_object_id}/associations/{to_object_type}",
    )


# ---------- Notes ----------

@mcp.tool()
async def create_note(
    body: str,
    associate_contact_ids: list[str] | None = None,
    associate_company_ids: list[str] | None = None,
    associate_deal_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Create a note engagement, optionally associated to contacts/companies/deals.

    HubSpot association type IDs used:
        202 = note->contact, 190 = note->company, 214 = note->deal.
    """
    associations: list[dict[str, Any]] = []
    for cid in associate_contact_ids or []:
        associations.append(
            {
                "to": {"id": cid},
                "types": [
                    {
                        "associationCategory": "HUBSPOT_DEFINED",
                        "associationTypeId": 202,
                    }
                ],
            }
        )
    for cid in associate_company_ids or []:
        associations.append(
            {
                "to": {"id": cid},
                "types": [
                    {
                        "associationCategory": "HUBSPOT_DEFINED",
                        "associationTypeId": 190,
                    }
                ],
            }
        )
    for did in associate_deal_ids or []:
        associations.append(
            {
                "to": {"id": did},
                "types": [
                    {
                        "associationCategory": "HUBSPOT_DEFINED",
                        "associationTypeId": 214,
                    }
                ],
            }
        )

    payload: dict[str, Any] = {
        "properties": {
            "hs_note_body": body,
            "hs_timestamp": "now",
        }
    }
    if associations:
        payload["associations"] = associations

    return await _request("POST", "/crm/v3/objects/notes", json=payload)


# ---------- Owners / Pipelines ----------

@mcp.tool()
async def list_owners(limit: int = 100) -> dict[str, Any]:
    """List HubSpot owners (users who can be assigned to records)."""
    return await _request(
        "GET", "/crm/v3/owners/", params={"limit": max(1, min(limit, 500))}
    )


@mcp.tool()
async def list_pipelines(object_type: str = "deals") -> dict[str, Any]:
    """List pipelines for an object type (deals or tickets)."""
    return await _request("GET", f"/crm/v3/pipelines/{object_type}")
