#!/usr/bin/env bash
# Setup reproducible del proyecto GCP. Idempotente en lo posible.
# Uso: PROJECT_ID=rag-normativa-XXXX BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX ./infra/setup.sh
set -euo pipefail

: "${PROJECT_ID:?definir PROJECT_ID}"
: "${BILLING_ACCOUNT:?definir BILLING_ACCOUNT}"
REGION="${REGION:-us-central1}"
BUCKET="${PROJECT_ID}-docs"

gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1 || gcloud projects create "$PROJECT_ID" --name="rag-normativa"
gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT"
gcloud config set project "$PROJECT_ID"

gcloud services enable \
  aiplatform.googleapis.com run.googleapis.com storage.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com cloudbuild.googleapis.com \
  billingbudgets.googleapis.com discoveryengine.googleapis.com iamcredentials.googleapis.com

gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access

# Alerta de presupuesto: 50% / 90% / 100% de 10 USD
gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" \
  --display-name="rag-normativa-budget" --budget-amount=10USD \
  --filter-projects="projects/$PROJECT_ID" \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0
