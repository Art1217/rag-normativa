#!/usr/bin/env bash
# Setup reproducible del proyecto GCP. Idempotente en lo posible.
# Uso:
#   PROJECT_ID=rag-normativa-XXXX BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX \
#   GITHUB_REPO=usuario/rag-normativa QDRANT_URL=https://... ./infra/setup.sh
# La API key de Qdrant se pide por stdin (no queda en el historial de la terminal).
set -euo pipefail

: "${PROJECT_ID:?definir PROJECT_ID}"
: "${BILLING_ACCOUNT:?definir BILLING_ACCOUNT}"
: "${GITHUB_REPO:?definir GITHUB_REPO (usuario/repo)}"
: "${QDRANT_URL:?definir QDRANT_URL}"
REGION="${REGION:-us-central1}"
BUCKET="${PROJECT_ID}-docs"
RUNTIME_SA="rag-runtime@${PROJECT_ID}.iam.gserviceaccount.com"
DEPLOY_SA="rag-deployer@${PROJECT_ID}.iam.gserviceaccount.com"

# --- Proyecto, billing y APIs --------------------------------------------------------------
gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1 || gcloud projects create "$PROJECT_ID" --name="rag-normativa"
gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT"
gcloud config set project "$PROJECT_ID"
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')

gcloud services enable \
  aiplatform.googleapis.com run.googleapis.com storage.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com cloudscheduler.googleapis.com cloudbuild.googleapis.com \
  billingbudgets.googleapis.com discoveryengine.googleapis.com iamcredentials.googleapis.com

# --- Almacenamiento ------------------------------------------------------------------------
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access
gcloud artifacts repositories describe rag --location="$REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create rag --repository-format=docker --location="$REGION"

# --- Cuenta de servicio del servicio (mínimo privilegio) -----------------------------------
gcloud iam service-accounts describe "$RUNTIME_SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create rag-runtime --display-name="rag-normativa Cloud Run"
# Ojo: discoveryengine.viewer (no .user) es el que incluye rankingConfigs.rank.
for role in roles/aiplatform.user roles/discoveryengine.viewer; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$RUNTIME_SA" \
    --role="$role" --condition=None --quiet >/dev/null
done

# --- Secreto: API key de Qdrant ------------------------------------------------------------
if ! gcloud secrets describe qdrant-api-key >/dev/null 2>&1; then
  read -rsp "QDRANT_API_KEY: " QDRANT_API_KEY && echo
  printf '%s' "$QDRANT_API_KEY" | gcloud secrets create qdrant-api-key --data-file=- --replication-policy=automatic
fi
gcloud secrets add-iam-policy-binding qdrant-api-key --member="serviceAccount:$RUNTIME_SA" \
  --role=roles/secretmanager.secretAccessor >/dev/null

# --- Deploy desde GitHub Actions sin llaves (Workload Identity Federation) -----------------
gcloud iam workload-identity-pools describe github --location=global >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools create github --location=global --display-name="GitHub Actions"
gcloud iam workload-identity-pools providers describe github-oidc --location=global \
  --workload-identity-pool=github >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools providers create-oidc github-oidc --location=global \
    --workload-identity-pool=github \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition="assertion.repository=='${GITHUB_REPO}' && assertion.ref=='refs/heads/main'"
gcloud iam service-accounts describe "$DEPLOY_SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create rag-deployer --display-name="rag-normativa deploy (GitHub Actions)"
for role in roles/run.admin roles/artifactregistry.writer; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$DEPLOY_SA" \
    --role="$role" --condition=None --quiet >/dev/null
done
gcloud iam service-accounts add-iam-policy-binding "$RUNTIME_SA" \
  --member="serviceAccount:$DEPLOY_SA" --role=roles/iam.serviceAccountUser >/dev/null
gcloud iam service-accounts add-iam-policy-binding "$DEPLOY_SA" --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository/${GITHUB_REPO}" >/dev/null

# max-instances=1: el límite por IP y el tope de gasto diario viven en memoria; con más
# instancias cada una llevaría su propia cuenta.
# --- Primer deploy (los siguientes los hace GitHub Actions) --------------------------------
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/rag/app:v1"
gcloud builds submit --region="$REGION" --tag "$IMAGE" .
gcloud run deploy rag-normativa --region="$REGION" --image="$IMAGE" \
  --service-account="$RUNTIME_SA" --allow-unauthenticated \
  --memory=1Gi --cpu=1 --concurrency=20 --timeout=120 \
  --min-instances=0 --max-instances=1 --cpu-boost \
  --set-env-vars="GCP_PROJECT=${PROJECT_ID},QDRANT_URL=${QDRANT_URL},QDRANT_COLLECTION=normativa" \
  --set-secrets="QDRANT_API_KEY=qdrant-api-key:latest"

# --- Reindexación semanal: Cloud Scheduler → Cloud Run Job (misma imagen que la API) --------
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$RUNTIME_SA" \
  --role=roles/storage.objectUser >/dev/null
gcloud run jobs deploy rag-reindex --region="$REGION" --image="$IMAGE" \
  --service-account="$RUNTIME_SA" --command=python --args=-m,app.ingestion.cli,reindex \
  --memory=1Gi --cpu=1 --max-retries=0 --task-timeout=30m \
  --set-env-vars="GCP_PROJECT=${PROJECT_ID},QDRANT_URL=${QDRANT_URL},QDRANT_COLLECTION=normativa" \
  --set-secrets="QDRANT_API_KEY=qdrant-api-key:latest"
gcloud run jobs add-iam-policy-binding rag-reindex --region="$REGION" \
  --member="serviceAccount:$RUNTIME_SA" --role=roles/run.invoker >/dev/null
gcloud scheduler jobs describe rag-reindex-semanal --location="$REGION" >/dev/null 2>&1 || \
  gcloud scheduler jobs create http rag-reindex-semanal --location="$REGION" \
    --schedule="0 6 * * 1" --time-zone="America/Lima" --http-method=POST \
    --uri="https://run.googleapis.com/v2/projects/${PROJECT_ID}/locations/${REGION}/jobs/rag-reindex:run" \
    --oauth-service-account-email="$RUNTIME_SA"

# --- Langfuse (opcional): trazas y votos ----------------------------------------------------
if [ -n "${LANGFUSE_PUBLIC_KEY:-}" ]; then
  read -rsp "LANGFUSE_SECRET_KEY: " LANGFUSE_SECRET_KEY && echo
  printf '%s' "$LANGFUSE_SECRET_KEY" | gcloud secrets create langfuse-secret-key --data-file=- --replication-policy=automatic
  gcloud secrets add-iam-policy-binding langfuse-secret-key --member="serviceAccount:$RUNTIME_SA" \
    --role=roles/secretmanager.secretAccessor >/dev/null
  gcloud run services update rag-normativa --region="$REGION" \
    --update-secrets="LANGFUSE_SECRET_KEY=langfuse-secret-key:latest" \
    --update-env-vars="LANGFUSE_PUBLIC_KEY=${LANGFUSE_PUBLIC_KEY},LANGFUSE_BASE_URL=${LANGFUSE_BASE_URL:-https://us.cloud.langfuse.com}"
fi

# --- Alerta de presupuesto (requiere ser administrador de la cuenta de facturación) --------
gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" \
  --display-name="rag-normativa-budget" --budget-amount=10USD \
  --filter-projects="projects/$PROJECT_ID" \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0 || \
  echo "⚠ No se pudo crear la alerta de presupuesto: créala en la consola (Facturación → Presupuestos)."
