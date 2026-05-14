#!/usr/bin/env bash
# One-shot deploy: HubSpot multi-tenant OAuth MCP server to Cloud Run.
#
# Prerequisites (one-time, see README):
#   1. GCP project with billing enabled.
#   2. APIs enabled: run, artifactregistry, cloudbuild, secretmanager,
#      iam, firestore.
#   3. Three secrets in Secret Manager:
#         HUBSPOT_CLIENT_ID
#         HUBSPOT_CLIENT_SECRET
#         OAUTH_STATE_SECRET   (random 32+ bytes)
#   4. Firestore in Native mode in $REGION.
#
# Usage:
#   ./deploy.sh
#
# Override defaults via env vars:
#   PROJECT_ID=my-proj REGION=asia-southeast1 ./deploy.sh
#
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-asia-southeast1}"
SERVICE="${SERVICE:-hubspot-mcp}"
REPO="${REPO:-mcp-servers}"

if [[ -z "${PROJECT_ID}" ]]; then
  echo "ERROR: PROJECT_ID not set and no default gcloud project configured." >&2
  echo "Run: gcloud config set project YOUR_PROJECT_ID" >&2
  exit 1
fi

IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${SERVICE}:latest"
RUNTIME_SA="${SERVICE}-sa@${PROJECT_ID}.iam.gserviceaccount.com"

echo "== Config =="
echo "  PROJECT_ID = ${PROJECT_ID}"
echo "  REGION     = ${REGION}"
echo "  SERVICE    = ${SERVICE}"
echo "  REPO       = ${REPO}"
echo "  IMAGE      = ${IMAGE}"
echo "  RUNTIME SA = ${RUNTIME_SA}"
echo

echo "== Ensuring Artifact Registry repo exists =="
if ! gcloud artifacts repositories describe "${REPO}" \
    --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud artifacts repositories create "${REPO}" \
    --repository-format=docker \
    --location="${REGION}" \
    --description="MCP server images" \
    --project="${PROJECT_ID}"
else
  echo "  exists."
fi

echo "== Ensuring runtime service account exists =="
if ! gcloud iam service-accounts describe "${RUNTIME_SA}" \
    --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${SERVICE}-sa" \
    --display-name="HubSpot MCP runtime" \
    --project="${PROJECT_ID}"
else
  echo "  exists."
fi

echo "== Granting runtime SA access to secrets =="
for SECRET in HUBSPOT_CLIENT_ID HUBSPOT_CLIENT_SECRET OAUTH_STATE_SECRET; do
  if ! gcloud secrets describe "${SECRET}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    echo "  ERROR: secret '${SECRET}' does not exist in project ${PROJECT_ID}." >&2
    echo "  Create it before re-running this script (see README)." >&2
    exit 1
  fi
  gcloud secrets add-iam-policy-binding "${SECRET}" \
    --member="serviceAccount:${RUNTIME_SA}" \
    --role="roles/secretmanager.secretAccessor" \
    --project="${PROJECT_ID}" \
    --condition=None >/dev/null
  echo "  ${SECRET} -> ${RUNTIME_SA}"
done

echo "== Granting runtime SA Firestore access =="
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${RUNTIME_SA}" \
  --role="roles/datastore.user" \
  --condition=None \
  --quiet >/dev/null

echo "== Building image with Cloud Build =="
gcloud builds submit \
  --tag "${IMAGE}" \
  --project="${PROJECT_ID}"

echo "== Deploying to Cloud Run =="
gcloud run deploy "${SERVICE}" \
  --image="${IMAGE}" \
  --region="${REGION}" \
  --platform=managed \
  --service-account="${RUNTIME_SA}" \
  --allow-unauthenticated \
  --set-secrets="HUBSPOT_CLIENT_ID=HUBSPOT_CLIENT_ID:latest,HUBSPOT_CLIENT_SECRET=HUBSPOT_CLIENT_SECRET:latest,OAUTH_STATE_SECRET=OAUTH_STATE_SECRET:latest" \
  --set-env-vars="GOOGLE_CLOUD_PROJECT=${PROJECT_ID}" \
  --port=8080 \
  --cpu=1 \
  --memory=512Mi \
  --min-instances=0 \
  --max-instances=5 \
  --timeout=300 \
  --project="${PROJECT_ID}"

URL="$(gcloud run services describe "${SERVICE}" \
  --region="${REGION}" --project="${PROJECT_ID}" \
  --format='value(status.url)')"

echo
echo "== Deployed =="
echo "  Service URL    : ${URL}"
echo "  Install page   : ${URL}/"
echo "  Install OAuth  : ${URL}/oauth/install"
echo "  OAuth callback : ${URL}/oauth/callback   <-- register this in HubSpot app"
echo "  MCP endpoint   : ${URL}/mcp"
echo
echo "Next step: in your HubSpot Public App, add ${URL}/oauth/callback as an"
echo "authorized redirect URL. Then visit ${URL}/oauth/install to install."
