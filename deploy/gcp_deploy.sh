#!/usr/bin/env bash
# One-shot setup / update on Google Cloud. Run it in Cloud Shell from the project folder:
#     bash deploy/gcp_deploy.sh
# Safe to run again: it updates what exists and keeps your secrets and schedule state.
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
REGION="${REGION:-europe-west1}"
JOB="${JOB:-outreach}"
SCHEDULER="${JOB}-tick"
SA_NAME="${SA_NAME:-outreach}"
# UTC hours where a target timezone is in its 09:00-10:30 window
# (Madrid/London/Istanbul 6-10, New York 13-15, Los Angeles 16-18, Sydney 22-00)
SCHEDULE="${SCHEDULE:-5,25,45 0,6-10,13-18,22,23 * * *}"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mSTOP: %s\033[0m\n' "$*"; exit 1; }

[ -n "$PROJECT" ] || die "No project selected. Run: gcloud config set project PROJECT_ID"
SA="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
say "Project: $PROJECT   Region: $REGION   Job: $JOB   Service account: $SA"

say "Checking billing (required by Cloud Run even inside the free tier)"
billing="$(gcloud billing projects describe "$PROJECT" --format='value(billingEnabled)' 2>/dev/null || true)"
[ "$billing" = "True" ] || die "Billing is not enabled for $PROJECT.
  Console > Billing > Link a billing account, then run this script again.
  Tip: Billing > Budgets & alerts > create a 1 USD budget to get an email if anything is ever charged."

say "Enabling APIs (first time takes 1-2 minutes)"
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com secretmanager.googleapis.com \
  cloudbuild.googleapis.com artifactregistry.googleapis.com compute.googleapis.com sheets.googleapis.com \
  --project "$PROJECT"

say "Service account"
if ! gcloud iam service-accounts describe "$SA" --project "$PROJECT" >/dev/null 2>&1; then
  gcloud iam service-accounts create "$SA_NAME" --display-name "Outreach job" --project "$PROJECT"
  echo "Created $SA. SHARE THE GOOGLE SHEET WITH THIS ADDRESS AS EDITOR."
else
  echo "Using existing $SA (it must be an Editor on the Google Sheet)"
fi

say "Allowing Cloud Build to build the container"
NUM="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member "serviceAccount:${NUM}-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition=None --quiet >/dev/null

ensure_secret() {
  local name="$1" prompt="$2" val=""
  if gcloud secrets describe "$name" --project "$PROJECT" >/dev/null 2>&1; then
    echo "Secret $name already exists (kept). To change it: bash deploy/ctl.sh secret $name"
  else
    read -rsp "$prompt (input is hidden, paste and press Enter): " val; echo
    [ -n "$val" ] || die "$name is empty"
    printf '%s' "$val" | gcloud secrets create "$name" --data-file=- --replication-policy=automatic --project "$PROJECT" >/dev/null
    echo "Saved $name"
  fi
  gcloud secrets add-iam-policy-binding "$name" --member "serviceAccount:$SA" \
    --role roles/secretmanager.secretAccessor --project "$PROJECT" --quiet >/dev/null
}
say "Secrets"
ensure_secret SMTP_PASSWORD "Google app password (16 characters)"
ensure_secret HUNTER_API_KEY "Hunter.io API key"

say "Building and deploying the job (3-5 minutes the first time)"
gcloud run jobs deploy "$JOB" --source . --region "$REGION" --project "$PROJECT" \
  --service-account "$SA" \
  --env-vars-file deploy/env.yaml \
  --set-secrets "SMTP_PASSWORD=SMTP_PASSWORD:latest,HUNTER_API_KEY=HUNTER_API_KEY:latest" \
  --tasks 1 --parallelism 1 --max-retries 0 --task-timeout 30m --memory 512Mi --cpu 1 --quiet

gcloud run jobs add-iam-policy-binding "$JOB" --region "$REGION" --project "$PROJECT" \
  --member "serviceAccount:$SA" --role roles/run.invoker --quiet >/dev/null

say "Schedule"
URI="https://run.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/jobs/${JOB}:run"
if gcloud scheduler jobs describe "$SCHEDULER" --location "$REGION" --project "$PROJECT" >/dev/null 2>&1; then
  gcloud scheduler jobs update http "$SCHEDULER" --location "$REGION" --project "$PROJECT" \
    --schedule "$SCHEDULE" --time-zone "Etc/UTC" --uri "$URI" --http-method POST \
    --oauth-service-account-email "$SA" --quiet >/dev/null
  echo "Schedule updated (state kept: $(gcloud scheduler jobs describe "$SCHEDULER" --location "$REGION" --project "$PROJECT" --format='value(state)'))"
else
  gcloud scheduler jobs create http "$SCHEDULER" --location "$REGION" --project "$PROJECT" \
    --schedule "$SCHEDULE" --time-zone "Etc/UTC" --uri "$URI" --http-method POST \
    --oauth-service-account-email "$SA" --quiet >/dev/null
  gcloud scheduler jobs pause "$SCHEDULER" --location "$REGION" --project "$PROJECT" --quiet >/dev/null
  echo "Schedule created and PAUSED. Start it with: bash deploy/ctl.sh schedule-on"
fi

say "Health check (doctor). Nothing is sent."
bash deploy/ctl.sh doctor || true

cat <<EOF

Done. Useful commands (run from this folder):
  bash deploy/ctl.sh doctor              # connections + DNS check
  bash deploy/ctl.sh preview             # see every email that would go out
  bash deploy/ctl.sh test-send you@x.com # ONE real email to yourself
  bash deploy/ctl.sh schedule-on         # start the automatic runs (still dry-run while DRY_RUN=true)
  bash deploy/ctl.sh live-on             # real sending (DRY_RUN=false)
  bash deploy/ctl.sh logs                # last run's output
EOF
