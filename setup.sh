#!/bin/bash
# =============================================================================
# naciri-etl — Full GCP Cloud Deployment Setup
# Run this ONCE to provision all infrastructure.
# Prerequisites: gcloud CLI installed and authenticated (gcloud auth login)
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# CONFIGURATION — edit these before running
# ---------------------------------------------------------------------------
PROJECT_ID="naciri-etl"                    # GCP project ID (must be globally unique)
REGION="europe-west1"                      # GCP region (change to your nearest)
JOB_NAME="naciri-etl-job"
SCHEDULER_NAME="naciri-etl-daily"
SCHEDULE="0 6 * * *"                       # Every day at 06:00 UTC
REPO_NAME="naciri-etl-repo"
IMAGE_NAME="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO_NAME}/naciri-etl"
SA_NAME="naciri-etl-sa"                    # Service account name
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

# ---------------------------------------------------------------------------
# Secrets — fill these values before running
# ---------------------------------------------------------------------------
DASHBOARD_URL="https://your-dashboard.example.com/login"
DASHBOARD_USERNAME="your-username"
DASHBOARD_PASSWORD="your-password"
DASHBOARD_USERNAME_SELECTOR="input[name='username']"
DASHBOARD_PASSWORD_SELECTOR="input[name='password']"
DASHBOARD_SUBMIT_SELECTOR="button[type='submit']"
DASHBOARD_TABLE_SELECTOR="table"
DASHBOARD_DATA_URL=""                      # Leave empty if same as login URL

TENANT_ID="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
CLIENT_ID="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
CLIENT_SECRET="your-azure-client-secret"
SHAREPOINT_SITE_ID="contoso.sharepoint.com,xxxx,xxxx"
EXCEL_ITEM_ID="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
WORKSHEET_NAME="DailyPricing"
TABLE_NAME="PricingTable"

LANGSMITH_API_KEY="lsv2_pt_your_key"
LANGSMITH_PROJECT="naciri-etl-production"

# ---------------------------------------------------------------------------
# 1. Create GCP Project
# ---------------------------------------------------------------------------
echo ">>> Creating GCP project: ${PROJECT_ID}"
gcloud projects create "${PROJECT_ID}" --name="Naciri ETL" || echo "Project may already exist, continuing..."
gcloud config set project "${PROJECT_ID}"

echo ">>> Linking billing account..."
BILLING_ACCOUNT=$(gcloud billing accounts list --format="value(name)" --limit=1)
gcloud billing projects link "${PROJECT_ID}" --billing-account="${BILLING_ACCOUNT}"

# ---------------------------------------------------------------------------
# 2. Enable required APIs
# ---------------------------------------------------------------------------
echo ">>> Enabling APIs..."
gcloud services enable \
  run.googleapis.com \
  cloudscheduler.googleapis.com \
  secretmanager.googleapis.com \
  artifactregistry.googleapis.com \
  aiplatform.googleapis.com \
  cloudbuild.googleapis.com \
  --project="${PROJECT_ID}"

echo ">>> APIs enabled."

# ---------------------------------------------------------------------------
# 3. Create service account with MINIMAL permissions
# ---------------------------------------------------------------------------
echo ">>> Creating service account: ${SA_NAME}"
gcloud iam service-accounts create "${SA_NAME}" \
  --display-name="Naciri ETL Service Account" \
  --project="${PROJECT_ID}" || echo "Service account may already exist, continuing..."

# Minimal roles only:
# - Vertex AI User: call Gemini API
# - Secret Manager Secret Accessor: read secrets
# - Cloud Run Job Invoker: allow Scheduler to trigger the job (assigned to Scheduler SA later)
echo ">>> Granting minimal IAM roles..."
for ROLE in \
  "roles/aiplatform.user" \
  "roles/secretmanager.secretAccessor"; do
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="${ROLE}" \
    --condition=None \
    --quiet
done
echo ">>> IAM roles assigned."

# ---------------------------------------------------------------------------
# 4. Create Artifact Registry repository
# ---------------------------------------------------------------------------
echo ">>> Creating Artifact Registry repository..."
gcloud artifacts repositories create "${REPO_NAME}" \
  --repository-format=docker \
  --location="${REGION}" \
  --description="Naciri ETL Docker images" \
  --project="${PROJECT_ID}" || echo "Repository may already exist, continuing..."

# ---------------------------------------------------------------------------
# 5. Store all secrets in Secret Manager
# ---------------------------------------------------------------------------
echo ">>> Creating secrets in Secret Manager..."

create_secret() {
  local SECRET_NAME="$1"
  local SECRET_VALUE="$2"
  gcloud secrets create "${SECRET_NAME}" \
    --project="${PROJECT_ID}" \
    --replication-policy="automatic" 2>/dev/null || true
  echo -n "${SECRET_VALUE}" | gcloud secrets versions add "${SECRET_NAME}" \
    --data-file=- \
    --project="${PROJECT_ID}"
  echo "  ✓ ${SECRET_NAME}"
}

create_secret "DASHBOARD_URL"                  "${DASHBOARD_URL}"
create_secret "DASHBOARD_USERNAME"             "${DASHBOARD_USERNAME}"
create_secret "DASHBOARD_PASSWORD"             "${DASHBOARD_PASSWORD}"
create_secret "DASHBOARD_USERNAME_SELECTOR"    "${DASHBOARD_USERNAME_SELECTOR}"
create_secret "DASHBOARD_PASSWORD_SELECTOR"    "${DASHBOARD_PASSWORD_SELECTOR}"
create_secret "DASHBOARD_SUBMIT_SELECTOR"      "${DASHBOARD_SUBMIT_SELECTOR}"
create_secret "DASHBOARD_TABLE_SELECTOR"       "${DASHBOARD_TABLE_SELECTOR}"
create_secret "DASHBOARD_DATA_URL"             "${DASHBOARD_DATA_URL}"
create_secret "TENANT_ID"                      "${TENANT_ID}"
create_secret "CLIENT_ID"                      "${CLIENT_ID}"
create_secret "CLIENT_SECRET"                  "${CLIENT_SECRET}"
create_secret "SHAREPOINT_SITE_ID"             "${SHAREPOINT_SITE_ID}"
create_secret "EXCEL_ITEM_ID"                  "${EXCEL_ITEM_ID}"
create_secret "WORKSHEET_NAME"                 "${WORKSHEET_NAME}"
create_secret "TABLE_NAME"                     "${TABLE_NAME}"
create_secret "LANGSMITH_API_KEY"              "${LANGSMITH_API_KEY}"
create_secret "LANGSMITH_PROJECT"              "${LANGSMITH_PROJECT}"

echo ">>> All secrets stored."

# ---------------------------------------------------------------------------
# 6. Build and push Docker image
# ---------------------------------------------------------------------------
echo ">>> Configuring Docker auth for Artifact Registry..."
gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet

echo ">>> Building Docker image..."
docker build -t "${IMAGE_NAME}:latest" .

echo ">>> Pushing image to Artifact Registry..."
docker push "${IMAGE_NAME}:latest"
echo ">>> Image pushed: ${IMAGE_NAME}:latest"

# ---------------------------------------------------------------------------
# 7. Create Cloud Run Job
# ---------------------------------------------------------------------------
echo ">>> Creating Cloud Run Job: ${JOB_NAME}..."
gcloud run jobs create "${JOB_NAME}" \
  --image="${IMAGE_NAME}:latest" \
  --region="${REGION}" \
  --service-account="${SA_EMAIL}" \
  --memory="2Gi" \
  --cpu="2" \
  --task-timeout="30m" \
  --max-retries=1 \
  --set-secrets="DASHBOARD_URL=DASHBOARD_URL:latest,\
DASHBOARD_USERNAME=DASHBOARD_USERNAME:latest,\
DASHBOARD_PASSWORD=DASHBOARD_PASSWORD:latest,\
DASHBOARD_USERNAME_SELECTOR=DASHBOARD_USERNAME_SELECTOR:latest,\
DASHBOARD_PASSWORD_SELECTOR=DASHBOARD_PASSWORD_SELECTOR:latest,\
DASHBOARD_SUBMIT_SELECTOR=DASHBOARD_SUBMIT_SELECTOR:latest,\
DASHBOARD_TABLE_SELECTOR=DASHBOARD_TABLE_SELECTOR:latest,\
DASHBOARD_DATA_URL=DASHBOARD_DATA_URL:latest,\
TENANT_ID=TENANT_ID:latest,\
CLIENT_ID=CLIENT_ID:latest,\
CLIENT_SECRET=CLIENT_SECRET:latest,\
SHAREPOINT_SITE_ID=SHAREPOINT_SITE_ID:latest,\
EXCEL_ITEM_ID=EXCEL_ITEM_ID:latest,\
WORKSHEET_NAME=WORKSHEET_NAME:latest,\
TABLE_NAME=TABLE_NAME:latest,\
LANGSMITH_API_KEY=LANGSMITH_API_KEY:latest,\
LANGSMITH_PROJECT=LANGSMITH_PROJECT:latest" \
  --set-env-vars="GCP_PROJECT_ID=${PROJECT_ID},GCP_LOCATION=${REGION},LOG_LEVEL=INFO,MAX_RETRIES=3" \
  --project="${PROJECT_ID}" || \
gcloud run jobs update "${JOB_NAME}" \
  --image="${IMAGE_NAME}:latest" \
  --region="${REGION}" \
  --project="${PROJECT_ID}"

echo ">>> Cloud Run Job created."

# ---------------------------------------------------------------------------
# 8. Create Cloud Scheduler trigger
# ---------------------------------------------------------------------------
echo ">>> Creating Cloud Scheduler job: ${SCHEDULER_NAME}..."

# Scheduler needs its own SA to invoke Cloud Run Jobs
SCHEDULER_SA="naciri-etl-scheduler@${PROJECT_ID}.iam.gserviceaccount.com"
gcloud iam service-accounts create "naciri-etl-scheduler" \
  --display-name="Naciri ETL Scheduler SA" \
  --project="${PROJECT_ID}" 2>/dev/null || true

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SCHEDULER_SA}" \
  --role="roles/run.invoker" \
  --condition=None \
  --quiet

JOB_RESOURCE="projects/${PROJECT_ID}/locations/${REGION}/jobs/${JOB_NAME}"

gcloud scheduler jobs create http "${SCHEDULER_NAME}" \
  --location="${REGION}" \
  --schedule="${SCHEDULE}" \
  --time-zone="UTC" \
  --uri="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/${JOB_NAME}:run" \
  --http-method=POST \
  --oauth-service-account-email="${SCHEDULER_SA}" \
  --project="${PROJECT_ID}" 2>/dev/null || \
gcloud scheduler jobs update http "${SCHEDULER_NAME}" \
  --location="${REGION}" \
  --schedule="${SCHEDULE}" \
  --project="${PROJECT_ID}"

echo ">>> Cloud Scheduler configured: runs at ${SCHEDULE} UTC daily."

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------
echo ""
echo "============================================================"
echo " DEPLOYMENT COMPLETE"
echo "============================================================"
echo " Cloud Run Job : ${JOB_NAME}"
echo " Region        : ${REGION}"
echo " Schedule      : ${SCHEDULE} UTC (daily)"
echo " Image         : ${IMAGE_NAME}:latest"
echo ""
echo " To run manually:"
echo "   gcloud run jobs execute ${JOB_NAME} --region=${REGION} --project=${PROJECT_ID}"
echo ""
echo " To view logs:"
echo "   gcloud logging read 'resource.type=cloud_run_job AND resource.labels.job_name=${JOB_NAME}' --project=${PROJECT_ID} --limit=50 --format='table(timestamp,textPayload)'"
echo "============================================================"
