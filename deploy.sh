#!/usr/bin/env bash
# Deploy the hosted AI Bit to Google Cloud Run. Run it in Google Cloud Shell:
#     bash deploy.sh
# It asks for the project ID, the Firebase Web API key, the OpenAI key and the
# Gmail account for the morning email. Keys and passwords go into Secret Manager
# and are never written to a file.
set -euo pipefail

REGION="${REGION:-europe-west1}"
MODEL="${OPENAI_MODEL:-gpt-6-luna}"

read -r -p "Firebase project ID: " PROJECT
read -r -p "Firebase Web API key (Project settings > General): " WEB_KEY
gcloud config set project "$PROJECT" >/dev/null

echo "Enabling Google Cloud services (about a minute)..."
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com cloudscheduler.googleapis.com firestore.googleapis.com

if ! gcloud secrets describe openai-key >/dev/null 2>&1; then
  read -r -s -p "OpenAI API key (hidden): " OPENAI_KEY; echo
  printf '%s' "$OPENAI_KEY" | gcloud secrets create openai-key --data-file=-
fi
if ! gcloud secrets describe smtp-password >/dev/null 2>&1; then
  echo "Morning email: a Gmail address and its 16-letter app password (not your normal password)."
  read -r -p "Gmail address that sends the email: " SMTP_USER
  read -r -s -p "Gmail app password (hidden): " SMTP_PASS; echo
  printf '%s' "${SMTP_PASS// /}" | gcloud secrets create smtp-password --data-file=-
  printf '%s' "$SMTP_USER" | gcloud secrets create smtp-user --data-file=-
fi
if ! gcloud secrets describe admin-emails >/dev/null 2>&1; then
  read -r -p "Your own sign-in email (this account gets the admin page): " ADMIN_EMAIL
  printf '%s' "$ADMIN_EMAIL" | gcloud secrets create admin-emails --data-file=-
fi
if ! gcloud secrets describe cron-token >/dev/null 2>&1; then
  openssl rand -hex 24 | tr -d '\n' | gcloud secrets create cron-token --data-file=-
fi

NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
ACCOUNT="$NUMBER-compute@developer.gserviceaccount.com"
for ROLE in roles/secretmanager.secretAccessor roles/datastore.user; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$ACCOUNT" --role="$ROLE" \
    --condition=None >/dev/null
done

echo "Building and deploying (5 to 10 minutes the first time)..."
gcloud run deploy aibit --source . --region "$REGION" --allow-unauthenticated \
  --memory 2Gi --cpu 1 --cpu-boost --timeout 900 --max-instances 2 \
  --set-env-vars "AIBIT_MODE=hosted,AIBIT_LLM_PROVIDER=openai,OPENAI_MODEL=$MODEL,AIBIT_FIREBASE_PROJECT=$PROJECT,AIBIT_FIREBASE_API_KEY=$WEB_KEY" \
  --set-secrets "OPENAI_API_KEY=openai-key:latest,AIBIT_CRON_TOKEN=cron-token:latest,AIBIT_SMTP_PASSWORD=smtp-password:latest,AIBIT_SMTP_USER=smtp-user:latest,AIBIT_ADMIN_EMAILS=admin-emails:latest"

URL=$(gcloud run services describe aibit --region "$REGION" --format='value(status.url)')
TOKEN=$(gcloud secrets versions access latest --secret=cron-token)
# The email needs the public address for its "Open AIbit" link.
gcloud run services update aibit --region "$REGION" --update-env-vars "AIBIT_APP_URL=$URL" >/dev/null

echo "Scheduling the daily edition for 06:00 Asia/Dubai..."
gcloud scheduler jobs delete aibit-daily --location "$REGION" --quiet >/dev/null 2>&1 || true
gcloud scheduler jobs create http aibit-daily --location "$REGION" \
  --schedule "0 6 * * *" --time-zone "Asia/Dubai" \
  --uri "$URL/api/tasks/collect" --http-method POST \
  --headers "X-Cron-Token=$TOKEN" --attempt-deadline 900s >/dev/null    # not printed: it shows the token

echo
echo "AI Bit is live at: $URL"
echo "Last step: in the Firebase console open Authentication > Settings > Authorized domains"
echo "and add: ${URL#https://}"
