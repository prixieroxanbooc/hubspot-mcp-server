# HubSpot MCP Server

A remote **Model Context Protocol (MCP)** server for the HubSpot CRM, deployed on **Google Cloud Run**. It lets any MCP-compatible AI client (Claude Desktop, Claude Code, ChatGPT, Cursor, etc.) read and write HubSpot CRM data through a standardized tool interface.

## What is MCP?

The [Model Context Protocol](https://modelcontextprotocol.io/) is an open standard that allows AI assistants to interact with external tools and data sources through a unified interface. Instead of building custom integrations for every AI client, you deploy one MCP server and any compatible client can use it.

## What This Does

This server authenticates HubSpot accounts via OAuth 2.0, issues per-portal API keys, and exposes HubSpot CRM operations as MCP tools. It is **multi-tenant** -- multiple HubSpot accounts can install it independently, each receiving their own API key.

## Features / MCP Tools

| Category | Tools |
|---|---|
| **Contacts** | `search_contacts`, `get_contact`, `create_contact`, `update_contact` |
| **Companies** | `search_companies`, `get_company`, `create_company`, `update_company` |
| **Deals** | `search_deals`, `get_deal`, `create_deal`, `update_deal` |
| **Associations** | `list_associations` |
| **Notes** | `create_note` (with optional associations to contacts, companies, deals) |
| **Owners** | `list_owners` |
| **Pipelines** | `list_pipelines` |

**16 tools** covering CRUD on contacts, companies, and deals, plus associations, notes, owners, and pipelines.

## Architecture

```mermaid
graph LR
    A[AI Client<br>Claude / ChatGPT / Cursor] -->|MCP over HTTP<br>Bearer API Key| B[Cloud Run<br>HubSpot MCP Server]
    B -->|OAuth 2.0<br>Access Token| C[HubSpot API]
    B -->|Read/Write<br>Tokens & Keys| D[Firestore]
    E[Browser] -->|OAuth Install Flow| B
    B -->|Consent Redirect| F[HubSpot OAuth]
```

### How it works

1. A HubSpot admin visits `/oauth/install` to authorize the app via OAuth 2.0.
2. The server exchanges the auth code for tokens, stores the refresh token (and a hashed API key) in Firestore, and displays a one-time API key.
3. An MCP client sends requests to `/mcp` with `Authorization: Bearer <api_key>`.
4. The auth middleware looks up the portal by API key hash, obtains a fresh HubSpot access token, and forwards the tool call to the HubSpot REST API.

## Tech Stack

- **Python 3.12** with async throughout
- **FastMCP** (from the `mcp` SDK) -- MCP server framework with Streamable HTTP transport
- **Starlette** -- ASGI framework (custom routes, middleware)
- **Uvicorn** -- ASGI server
- **httpx** -- async HTTP client for HubSpot API calls
- **Google Cloud Firestore** -- per-portal token and API key storage
- **Google Cloud Run** -- serverless container hosting (scales to zero)
- **Google Secret Manager** -- stores OAuth client credentials
- **Docker** -- container packaging

## Setup

### Prerequisites

- Google Cloud project with billing enabled
- HubSpot developer account with a Public App
- Python 3.12+
- `gcloud` CLI installed and authenticated

### 1. Enable GCP APIs

```bash
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com \
  firestore.googleapis.com \
  iam.googleapis.com
```

### 2. Create Firestore database

```bash
gcloud firestore databases create \
  --location="your-region" \
  --type=firestore-native
```

### 3. Create a HubSpot Public App

1. Go to **Settings > Integrations > Apps > Create app** in HubSpot.
2. On the **Auth** tab, add these scopes:
   - `oauth`
   - `crm.objects.contacts.read`, `crm.objects.contacts.write`
   - `crm.objects.companies.read`, `crm.objects.companies.write`
   - `crm.objects.deals.read`, `crm.objects.deals.write`
   - `crm.objects.owners.read`
   - `crm.schemas.contacts.read`, `crm.schemas.companies.read`, `crm.schemas.deals.read`
3. Set a placeholder redirect URL (update after deployment).
4. Copy the **Client ID** and **Client Secret**.

### 4. Store secrets

```bash
printf '%s' 'YOUR_CLIENT_ID' | \
  gcloud secrets create HUBSPOT_CLIENT_ID --data-file=- --replication-policy=automatic

printf '%s' 'YOUR_CLIENT_SECRET' | \
  gcloud secrets create HUBSPOT_CLIENT_SECRET --data-file=- --replication-policy=automatic

openssl rand -base64 48 | \
  gcloud secrets create OAUTH_STATE_SECRET --data-file=- --replication-policy=automatic
```

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `HUBSPOT_CLIENT_ID` | Yes | HubSpot Public App client ID |
| `HUBSPOT_CLIENT_SECRET` | Yes | HubSpot Public App client secret |
| `OAUTH_STATE_SECRET` | Yes | Random secret for HMAC-signing OAuth state (CSRF protection) |
| `GOOGLE_CLOUD_PROJECT` | Yes | GCP project ID (for Firestore) |
| `OAUTH_REDIRECT_URI` | No | Override auto-detected OAuth callback URL (useful for local dev) |
| `PORT` | No | Server port (default: `8080`, set automatically by Cloud Run) |

See `.env.example` for a template.

## Deployment

### Deploy to Cloud Run

```bash
./deploy.sh
```

The script handles everything: Artifact Registry repo, runtime service account, IAM bindings, Cloud Build, and Cloud Run deployment.

Override defaults with environment variables:

```bash
PROJECT_ID=your-gcp-project-id REGION=us-central1 ./deploy.sh
```

After deployment, update the **Redirect URL** in your HubSpot Public App to:

```
https://your-service-url.a.run.app/oauth/callback
```

### Local Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Firestore needs Application Default Credentials
gcloud auth application-default login

cp .env.example .env
# Edit .env with your values

export $(cat .env | grep -v '^#' | xargs)
python server.py
```

Visit `http://localhost:8080/oauth/install` to test the OAuth flow (register `http://localhost:8080/oauth/callback` in your HubSpot app).

## Usage

### Install the app on a HubSpot account

Visit `https://your-service-url.a.run.app/oauth/install` in a browser, authorize the app, and copy the API key displayed on the success page.

### Connect an MCP client

Add this to your MCP client config (Claude Desktop, Claude Code, etc.):

```json
{
  "mcpServers": {
    "hubspot": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote@latest",
        "https://your-service-url.a.run.app/mcp",
        "--header",
        "Authorization: Bearer YOUR_API_KEY"
      ]
    }
  }
}
```

For clients with native HTTP MCP support, point directly at:

```
POST https://your-service-url.a.run.app/mcp
Authorization: Bearer YOUR_API_KEY
```

### Smoke test

```bash
URL="https://your-service-url.a.run.app" API_KEY="hsmcp_your_key" ./test_local.sh
```

## Multi-Tenant

Each HubSpot account that installs the app gets its own isolated portal record in Firestore and its own API key. There is no shared state across portals. Re-installing for the same portal rotates the API key (the old one stops working).

## Security

- Refresh tokens are stored in Firestore (encrypted at rest by GCP).
- API keys are stored as SHA-256 hashes only -- a Firestore leak does not expose usable keys.
- OAuth state is HMAC-signed with a timestamp and nonce, expiring after 10 minutes.
- The `/mcp` endpoint is gated by per-portal API key at the application layer.
- The service is `--allow-unauthenticated` only so HubSpot can redirect to `/oauth/callback`.

## License

MIT License. See [LICENSE](LICENSE) for details.
