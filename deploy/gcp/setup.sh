#!/usr/bin/env bash
# Prepares a Google Cloud project for the app. Run it once; running it again is
# safe and brings everything up to date. It does not deploy the app.
#
#   deploy/gcp/setup.sh [--config FILE] [--yes] [--replace-fernet-key]
set -euo pipefail

# shellcheck source=../lib.sh
. "$(dirname "$0")/../lib.sh"

usage() {
  sed -n '2,5p' "$0" | sed 's/^# \{0,1\}//'
}

REPLACE_FERNET=0
while [ $# -gt 0 ]; do
  case $1 in
    --config) CONFIG_FILE=${2:?--config needs a file}; shift ;;
    --yes) ASSUME_YES=1 ;;
    --replace-fernet-key) REPLACE_FERNET=1 ;;
    -h | --help) usage; exit 0 ;;
    *) die "Unknown option $1. See --help." ;;
  esac
  shift
done

# What the secrets file may hold. Everything else is set by deploy.sh, and a
# value left over from an old host (BASE_URL, FRONTEND_URL) would break the app.
ALLOWED_SECRETS=' DATABASE_URL NEON_DB_URL GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET FERNET_KEY
  JWT_SECRET SESSION_SECRET INTERNAL_JOB_TOKEN TRACKING_FORWARD_TOKEN R2_ACCOUNT_ID
  R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY R2_BUCKET_NAME S3_ENDPOINT_URL S3_REGION
  S3_ACCESS_KEY_ID S3_SECRET_ACCESS_KEY S3_BUCKET_NAME '
GENERATED_SECRETS='INTERNAL_JOB_TOKEN TRACKING_FORWARD_TOKEN JWT_SECRET'

require_either() { # file name alternative
  [ -n "$(secret_value "$2" "$1")" ] || [ -n "$(secret_value "$3" "$1")" ] ||
    die "$1 needs $2 (or $3). Copy it from your current host."
}

# Stops before anything is changed if the file cannot work. Prints no values.
check_secrets_file() {
  local file=$SECRETS_FILE line number=0 key value
  [ -f "$file" ] || die "No secrets file at $file.
Copy deploy/gcp/secrets.env.example there, fill it in, and run this again."

  if git -C "$(dirname "$file")" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    if git -C "$(dirname "$file")" ls-files --error-unmatch "$(basename "$file")" >/dev/null 2>&1; then
      die "$file is tracked by git. Remove it from the repository and change every secret in it."
    fi
    git -C "$(dirname "$file")" check-ignore -q "$(basename "$file")" ||
      warn "$file is inside a git repository and not ignored. Do not commit it."
  fi

  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    line=${line%$'\r'}
    case $line in '' | '#'*) continue ;; esac
    key=${line%%=*}
    case $line in
      *=*) matches "$key" '^[A-Z][A-Z0-9_]*$' || die "$file line $number is not NAME=value." ;;
      *) die "$file line $number is not NAME=value." ;;
    esac
    case $ALLOWED_SECRETS in
      *[[:space:]]"$key"[[:space:]]*) ;;
      *) die "$file line $number: $key does not belong here. Delete the line.
(Addresses and modes are set from deploy/gcp/config.env.)" ;;
    esac
    value=$(unquote "${line#*=}")
    ! looks_like_placeholder "$value" || die "$file line $number: $key is still a placeholder."
  done <"$file"

  value=$(secret_value FERNET_KEY "$file")
  [ -n "$value" ] || die "FERNET_KEY is missing from $file.
It is never generated here: it decrypts the Gmail tokens already in your database.
Copy the exact value from your current host (Render: your service, Environment).
A different key would make every user connect Gmail again. Only for a database
with no users yet, make one with:
  python3 -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'"
  matches "$value" '^[A-Za-z0-9_-]{43}=$' ||
    die "FERNET_KEY in $file is not a Fernet key (44 characters ending in =)."

  require_either "$file" DATABASE_URL NEON_DB_URL
  value="$(secret_value DATABASE_URL "$file")$(secret_value NEON_DB_URL "$file")"
  case $value in
    *@localhost[:/]* | *@127.0.0.1[:/]*) die "The database URL points at this computer. Cloud Run cannot reach it." ;;
  esac
  require_either "$file" GOOGLE_CLIENT_ID GOOGLE_CLIENT_ID
  require_either "$file" GOOGLE_CLIENT_SECRET GOOGLE_CLIENT_SECRET
  require_either "$file" R2_ACCESS_KEY_ID S3_ACCESS_KEY_ID
  require_either "$file" R2_SECRET_ACCESS_KEY S3_SECRET_ACCESS_KEY
  require_either "$file" R2_BUCKET_NAME S3_BUCKET_NAME
  require_either "$file" R2_ACCOUNT_ID S3_ENDPOINT_URL

  for key in $GENERATED_SECRETS; do
    value=$(secret_value "$key" "$file")
    [ -z "$value" ] || matches "$value" '^[A-Za-z0-9_+/=.-]{16,}$' ||
      die "$key in $file must be at least 16 letters and digits. Delete it to have one made."
  done
}

exists() { gc "$@" >/dev/null 2>&1; }

bind_project() { # service-account role
  retry gc projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:$1" --role="$2" --condition=None >/dev/null
}

service_account() { # name description
  if ! exists iam service-accounts describe "$1@$PROJECT_ID.iam.gserviceaccount.com"; then
    gc iam service-accounts create "$1" --display-name="$2"
  fi
}

# "number,state" of every version of the secret, newest first.
secret_versions() {
  gc secrets versions list "$SECRET_NAME" '--sort-by=~createTime' \
    '--format=csv[no-heading](name.basename(),state)'
}

# Make the secret match the local file, filling in the random values it lacks.
sync_secret() {
  local versions latest key value stored="$TMP_DIR/stored.env"

  exists secrets describe "$SECRET_NAME" ||
    gc secrets create "$SECRET_NAME" --replication-policy=automatic
  versions=$(secret_versions)
  latest=$(printf '%s\n' "$versions" | awk -F, 'tolower($2) == "enabled" { print $1; exit }')

  chmod 600 "$SECRETS_FILE"
  if [ -n "$latest" ]; then
    (umask 077; gc secrets versions access "$latest" --secret="$SECRET_NAME" \
      --out-file="$stored" >/dev/null)
    value=$(secret_value FERNET_KEY "$stored")
    if [ -n "$value" ] && [ "$value" != "$(secret_value FERNET_KEY "$SECRETS_FILE")" ] &&
      [ "$REPLACE_FERNET" != 1 ]; then
      die "FERNET_KEY in $SECRETS_FILE differs from the one already stored.
Changing it disconnects every user's Gmail. Put the old value back, or pass
--replace-fernet-key if that is really what you want."
    fi
  fi

  # Start on a new line if the file does not end with one.
  [ -z "$(tail -c 1 "$SECRETS_FILE")" ] || printf '\n' >>"$SECRETS_FILE"
  for key in $GENERATED_SECRETS; do
    [ -z "$(secret_value "$key" "$SECRETS_FILE")" ] || continue
    value=''
    [ -z "$latest" ] || value=$(secret_value "$key" "$stored")
    if [ -z "$value" ]; then
      need openssl "It is used to make random secrets."
      value=$(openssl rand -hex 32)
      say "Made a new $key and added it to the secrets file."
    else
      say "Copied the stored $key into the secrets file."
    fi
    printf '%s=%s\n' "$key" "$value" >>"$SECRETS_FILE"
  done

  if [ -n "$latest" ] && cmp -s "$SECRETS_FILE" "$stored"; then
    say "The secret is up to date."
  else
    gc secrets versions add "$SECRET_NAME" --data-file="$SECRETS_FILE" >/dev/null
    say "Stored a new version of the secret. Redeploy for the app to read it."
  fi
  prune_secret_versions
}

# Six versions are free, and disabled ones count. Keep the newest, and the one
# before it disabled as a way back; destroy the rest.
prune_secret_versions() {
  local number state kept=0 versions
  versions=$(secret_versions)
  while IFS=, read -r number state; do
    [ -n "$number" ] || continue
    case $state in [Dd][Ee][Ss][Tt][Rr][Oo][Yy][Ee][Dd]) continue ;; esac
    kept=$((kept + 1))
    if [ "$kept" = 2 ]; then
      case $state in
        [Ee][Nn][Aa][Bb][Ll][Ee][Dd])
          gc secrets versions disable "$number" --secret="$SECRET_NAME" >/dev/null </dev/null ;;
      esac
    elif [ "$kept" -gt 2 ]; then
      gc secrets versions destroy "$number" --secret="$SECRET_NAME" --quiet >/dev/null </dev/null
    fi
  done <<<"$versions"
}

setup_queue() {
  local verb=update
  exists tasks queues describe "$QUEUE_NAME" --location="$REGION" || verb=create
  # A task works one user's queue for up to 4 minutes. A failed one is retried
  # with a growing wait; the hourly sweep catches anything given up on.
  gc tasks queues "$verb" "$QUEUE_NAME" --location="$REGION" \
    --max-dispatches-per-second=1 --max-concurrent-dispatches=5 \
    --max-attempts=20 --min-backoff=10s --max-backoff=600s >/dev/null
  retry gc tasks queues add-iam-policy-binding "$QUEUE_NAME" --location="$REGION" \
    --member="serviceAccount:$RUNTIME_SA" --role=roles/cloudtasks.enqueuer >/dev/null
}

scheduler_job() { # name schedule path method deadline [token]
  local verb=update flag=--update-headers flags="$TMP_DIR/headers.yaml"
  if ! exists scheduler jobs describe "$1" --location="$REGION"; then
    verb=create
    flag=--headers
  fi
  # The token goes in a file, so that it never appears on a command line. gcloud
  # prints the job, headers included, so its output is discarded.
  if [ -n "${6:-}" ]; then
    (umask 077; printf '%s:\n  X-Internal-Job-Token: "%s"\n' "$flag" "$6" >"$flags")
    gc scheduler jobs "$verb" http "$1" --location="$REGION" --schedule="$2" \
      --uri="$BASE_URL$3" --http-method="$4" --attempt-deadline="$5" \
      --flags-file="$flags" >/dev/null
    rm -f "$flags"
  else
    gc scheduler jobs "$verb" http "$1" --location="$REGION" --schedule="$2" \
      --uri="$BASE_URL$3" --http-method="$4" --attempt-deadline="$5" >/dev/null
  fi
}

manual_budget() { # why
  warn "No budget alert was set: $1.
Set one by hand: https://console.cloud.google.com/billing -> Budgets & alerts."
}

setup_budget() {
  local account currency amount=$BUDGET_AMOUNT name="$SERVICE budget" existing
  account=$(gc billing projects describe "$PROJECT_ID" '--format=value(billingAccountName)' 2>/dev/null) || account=''
  account=${account#billingAccounts/}
  [ -n "$account" ] || { manual_budget "the billing account could not be read"; return 0; }
  if [ -z "$amount" ]; then
    currency=$(gc billing accounts describe "$account" '--format=value(currencyCode)' 2>/dev/null) || currency=''
    [ "$currency" = USD ] || {
      manual_budget "the billing account is not known to be in US dollars (set BUDGET_AMOUNT in config.env, in its currency)"
      return 0
    }
    amount=1
  fi
  existing=$(gc billing budgets list --billing-account="$account" --billing-project="$PROJECT_ID" \
    --filter="displayName=\"$name\"" '--format=value(name)' 2>/dev/null) ||
    { manual_budget "you may not manage budgets on this billing account"; return 0; }
  if [ -n "$existing" ]; then
    say "The budget alert already exists."
    return 0
  fi
  gc billing budgets create --billing-account="$account" --billing-project="$PROJECT_ID" \
    --display-name="$name" --budget-amount="$amount" \
    --filter-projects="projects/$PROJECT_NUMBER" \
    --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0 \
    >/dev/null 2>&1 || manual_budget "creating it was refused"
}

# Lets the deploy workflow of this repository's main branch act as the deployer,
# with short-lived tokens and no key file.
setup_github() {
  local pool=github-actions verb=update-oidc condition
  condition="assertion.repository == '$GITHUB_REPOSITORY' && assertion.ref == 'refs/heads/main'"
  condition="$condition && assertion.workflow_ref == '$GITHUB_REPOSITORY/.github/workflows/deploy.yml@refs/heads/main'"

  exists iam workload-identity-pools describe "$pool" --location=global ||
    gc iam workload-identity-pools create "$pool" --location=global --display-name="GitHub Actions"
  exists iam workload-identity-pools providers describe "$SERVICE" --location=global \
    --workload-identity-pool="$pool" || verb=create-oidc
  gc iam workload-identity-pools providers "$verb" "$SERVICE" --location=global \
    --workload-identity-pool="$pool" \
    --issuer-uri=https://token.actions.githubusercontent.com \
    --attribute-mapping=google.subject=assertion.sub,attribute.repository=assertion.repository \
    --attribute-condition="$condition"
  retry gc iam service-accounts add-iam-policy-binding "$DEPLOY_SA" \
    --role=roles/iam.workloadIdentityUser \
    --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$pool/attribute.repository/$GITHUB_REPOSITORY" >/dev/null
}

# ---------------------------------------------------------------------------

load_config
need git "Install git."
require_gcloud
check_secrets_file
read_project_number
resolve_base_url
billing=$(gc billing projects describe "$PROJECT_ID" '--format=value(billingEnabled)' 2>/dev/null) || billing=''
case $billing in
  [Ff]alse) die "Project $PROJECT_ID has no billing account. Attach one first (README, step 1)." ;;
esac
make_tmp
confirm "This will create or update cloud resources for the app."

step "Enabling APIs (a few minutes the first time)"
gc services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com \
  secretmanager.googleapis.com cloudtasks.googleapis.com cloudscheduler.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  cloudresourcemanager.googleapis.com cloudbilling.googleapis.com billingbudgets.googleapis.com \
  storage.googleapis.com logging.googleapis.com

step "Image repository"
exists artifacts repositories describe "$AR_REPO" --location="$REGION" ||
  gc artifacts repositories create "$AR_REPO" --location="$REGION" --repository-format=docker
gc artifacts repositories set-cleanup-policies "$AR_REPO" --location="$REGION" \
  --policy="$GCP_DIR/cleanup-policy.json" --no-dry-run >/dev/null

step "Service accounts"
service_account "$SERVICE-run" "Runs the app"
service_account "$SERVICE-build" "Builds the image"
service_account "$SERVICE-deploy" "Deploys from GitHub"

step "Build bucket"
exists storage buckets describe "gs://$BUILD_BUCKET" ||
  gc storage buckets create "gs://$BUILD_BUCKET" --location="$REGION" \
    --uniform-bucket-level-access --public-access-prevention --soft-delete-duration=0
gc storage buckets update "gs://$BUILD_BUCKET" \
  --lifecycle-file="$GCP_DIR/build-bucket-lifecycle.json" >/dev/null

step "Secret"
sync_secret
retry gc secrets add-iam-policy-binding "$SECRET_NAME" \
  --member="serviceAccount:$RUNTIME_SA" --role=roles/secretmanager.secretAccessor >/dev/null

step "Task queue"
setup_queue

step "Permissions for building and deploying"
bind_project "$BUILD_SA" roles/logging.logWriter
retry gc artifacts repositories add-iam-policy-binding "$AR_REPO" --location="$REGION" \
  --member="serviceAccount:$BUILD_SA" --role=roles/artifactregistry.writer >/dev/null
retry gc storage buckets add-iam-policy-binding "gs://$BUILD_BUCKET" \
  --member="serviceAccount:$BUILD_SA" --role=roles/storage.objectViewer >/dev/null

bind_project "$DEPLOY_SA" roles/run.developer
bind_project "$DEPLOY_SA" roles/cloudbuild.builds.editor
bind_project "$DEPLOY_SA" roles/serviceusage.serviceUsageConsumer
retry gc artifacts repositories add-iam-policy-binding "$AR_REPO" --location="$REGION" \
  --member="serviceAccount:$DEPLOY_SA" --role=roles/artifactregistry.reader >/dev/null
for role in roles/storage.objectAdmin roles/storage.legacyBucketReader; do
  retry gc storage buckets add-iam-policy-binding "gs://$BUILD_BUCKET" \
    --member="serviceAccount:$DEPLOY_SA" --role="$role" >/dev/null
done
for account in "$RUNTIME_SA" "$BUILD_SA"; do
  retry gc iam service-accounts add-iam-policy-binding "$account" \
    --member="serviceAccount:$DEPLOY_SA" --role=roles/iam.serviceAccountUser >/dev/null
done

if [ -n "$GITHUB_REPOSITORY" ]; then
  step "Sign-in for GitHub Actions"
  setup_github
fi

step "Scheduled jobs"
scheduler_job "$SERVICE-sweep" '0 * * * *' /internal/jobs/sweep post 420s \
  "$(secret_value INTERNAL_JOB_TOKEN "$SECRETS_FILE")"
# Keeps one instance warm for faster pages. /health does not touch the database.
scheduler_job "$SERVICE-ping" '*/5 * * * *' /health get 30s

step "Budget alert"
setup_budget

step "Done"
say "The app's address will be: $BASE_URL"
say "Add this redirect URI to your Google OAuth client: $BASE_URL/auth/callback"
say "Next: deploy/gcp/deploy.sh"
if [ -n "$GITHUB_REPOSITORY" ]; then
  say ""
  say "To deploy from GitHub later, after a successful deploy from this computer:"
  say "  gh variable set DEPLOY_CONFIG < ${CONFIG_FILE#"$REPO_ROOT/"}"
  say "  gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --body projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github-actions/providers/$SERVICE"
  say "  gh variable set GCP_DEPLOY_SERVICE_ACCOUNT --body $DEPLOY_SA"
  say "  gh variable set DEPLOY_ENABLED --body true"
fi
