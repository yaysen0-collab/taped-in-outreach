#!/usr/bin/env bash
# Day-to-day control of the Cloud Run outreach job. Run in Cloud Shell from the project folder.
#   bash deploy/ctl.sh <command>
set -euo pipefail

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
REGION="${REGION:-europe-west1}"
JOB="${JOB:-outreach}"
SCHEDULER="${JOB}-tick"
G=(--region "$REGION" --project "$PROJECT")

usage() {
  cat <<'EOF'
Commands:
  doctor                 config, DNS (SPF/DKIM/DMARC), Hunter quota, Sheet, SMTP/IMAP login
  preview                every email that would be sent + its local send time
  verify [N]             Hunter find/verify for up to N contacts (default 10). Spends Hunter credits.
  test-send EMAIL        send ONE real email to EMAIL (yourself) to check inbox + headers
  run                    run one sending round now (dry-run while DRY_RUN=true)
  logs                   output of the latest run
  schedule-on|schedule-off   start/stop the automatic runs
  live-on|live-off       DRY_RUN=false / DRY_RUN=true
  set KEY=VALUE          change a setting (e.g. set MAX_PER_DAY=10, set WARMUP_START_DATE=2026-12-21)
  secret NAME            replace a secret (SMTP_PASSWORD or HUNTER_API_KEY)
  status                 schedule state + current settings
EOF
}

execute() {
  # Run the job once with the given CLI arguments and print its output.
  local args
  args="$(IFS=,; echo "$*")"
  echo "Running: python -m outreach $*"
  local name
  name="$(gcloud run jobs execute "$JOB" "${G[@]}" --args="$args" --wait --format='value(metadata.name)' 2>/dev/null)" || true
  logs "$name"
}

logs() {
  local name="${1:-}"
  if [ -z "$name" ]; then
    name="$(gcloud run jobs executions list --job "$JOB" "${G[@]}" --limit 1 --format='value(metadata.name)')"
  fi
  echo "---- output of $name ----"
  local out="" i
  for i in 1 2 3 4 5 6; do  # logs can take a few seconds to arrive
    out="$(gcloud logging read \
      "resource.type=\"cloud_run_job\" AND resource.labels.job_name=\"$JOB\" AND labels.\"run.googleapis.com/execution_name\"=\"$name\"" \
      --project "$PROJECT" --limit 300 --freshness 2d --order asc --format='value(textPayload)')"
    [ -n "$out" ] && break
    sleep 10
  done
  echo "${out:-(no output yet: try again in a minute with  bash deploy/ctl.sh logs)}"
}

cmd="${1:-}"; shift || true
case "$cmd" in
  doctor)       execute doctor --connect ;;
  preview)      execute preview --all ;;
  verify)       execute verify --live --limit "${1:-10}" ;;
  test-send)    [ -n "${1:-}" ] || { echo "usage: test-send you@example.com"; exit 1; }
                execute test-send --live --to "$1" ;;
  run)          execute run --live ;;
  logs)         logs "${1:-}" ;;
  schedule-on)  gcloud scheduler jobs resume "$SCHEDULER" --location "$REGION" --project "$PROJECT" && echo "Automatic runs: ON" ;;
  schedule-off) gcloud scheduler jobs pause "$SCHEDULER" --location "$REGION" --project "$PROJECT" && echo "Automatic runs: OFF" ;;
  live-on)      gcloud run jobs update "$JOB" "${G[@]}" --update-env-vars DRY_RUN=false --quiet && echo "LIVE: real emails will be sent" ;;
  live-off)     gcloud run jobs update "$JOB" "${G[@]}" --update-env-vars DRY_RUN=true --quiet && echo "DRY-RUN: nothing will be sent" ;;
  set)          [ -n "${1:-}" ] || { echo "usage: set KEY=VALUE"; exit 1; }
                gcloud run jobs update "$JOB" "${G[@]}" --update-env-vars "$1" --quiet && echo "Set $1" ;;
  secret)       [ -n "${1:-}" ] || { echo "usage: secret SMTP_PASSWORD|HUNTER_API_KEY"; exit 1; }
                read -rsp "New value for $1 (hidden): " v; echo
                printf '%s' "$v" | gcloud secrets versions add "$1" --data-file=- --project "$PROJECT" >/dev/null && echo "Updated $1" ;;
  status)       echo "Schedule: $(gcloud scheduler jobs describe "$SCHEDULER" --location "$REGION" --project "$PROJECT" --format='value(state)')"
                gcloud run jobs describe "$JOB" "${G[@]}" --format='yaml(spec.template.spec.template.spec.containers[0].env)' ;;
  *)            usage ;;
esac
