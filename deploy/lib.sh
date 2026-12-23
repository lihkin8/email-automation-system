# shellcheck shell=bash
# Shared by the deploy scripts: configuration, checks and messages. Sourced, not run.
# Written for bash 3.2, which is what macOS ships.

# Some of these are read only by the scripts that source this file.
# shellcheck disable=SC2034

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
GCP_DIR="$REPO_ROOT/deploy/gcp"
CONFIG_FILE="$GCP_DIR/config.env"
ASSUME_YES=0
TMP_DIR=''

# Every gcloud call names its project. Prompts are off so that nothing waits for
# an answer or changes a gcloud default.
export CLOUDSDK_CORE_DISABLE_PROMPTS=1

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "'$1' is not installed. $2"; }

make_tmp() {
  TMP_DIR=$(mktemp -d "${TMPDIR:-/tmp}/deploy.XXXXXX")
  trap 'rm -rf "$TMP_DIR"' EXIT
}

# Try a command a few times: new accounts and roles take a moment to exist.
retry() {
  local attempt=1
  until "$@"; do
    [ "$attempt" -lt 6 ] || return 1
    attempt=$((attempt + 1))
    sleep "${RETRY_SLEEP:-10}"
  done
}

unquote() {
  local value=$1
  case $value in
    \"*\") value=${value#\"}; value=${value%\"} ;;
    \'*\') value=${value#\'}; value=${value%\'} ;;
  esac
  printf '%s' "$value"
}

matches() {
  local pattern=$2
  [[ $1 =~ $pattern ]]
}

looks_like_placeholder() {
  case $1 in
    *your-* | *YOUR* | *replace* | *REPLACE* | *changeme* | *example* | *'<'*) return 0 ;;
  esac
  return 1
}

# Read KEY=VALUE lines. The file is never executed.
read_config_file() {
  local line number=0 key value
  [ -f "$CONFIG_FILE" ] || die "No configuration file at $CONFIG_FILE.
Copy deploy/gcp/config.env.example to deploy/gcp/config.env and fill it in."
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    line=${line%$'\r'}
    case $line in '' | '#'*) continue ;; esac
    case $line in *=*) ;; *) die "$CONFIG_FILE line $number is not KEY=value." ;; esac
    key=${line%%=*}
    value=${line#*=}
    value=${value%%[[:space:]]#*}
    value=${value%"${value##*[![:space:]]}"}
    value=$(unquote "$value")
    case $key in
      PROJECT_ID | REGION | SERVICE | MIN_INSTANCES | MAX_INSTANCES | CONCURRENCY | \
        REQUEST_TIMEOUT | BASE_URL | TRACKING_BASE_URL | SECRETS_FILE | GITHUB_REPOSITORY | \
        BUDGET_AMOUNT | TRACKER_URL | LEGACY_KEEPALIVE_URL)
        printf -v "$key" '%s' "$value"
        ;;
      *) die "$CONFIG_FILE line $number: unknown setting '$key'." ;;
    esac
  done <"$CONFIG_FILE"
}

check_number() { # name value lowest highest
  matches "$2" '^[0-9]{1,6}$' && [ "$2" -ge "$3" ] && [ "$2" -le "$4" ] ||
    die "$1 in $CONFIG_FILE must be a number from $3 to $4."
}

check_url() { # name: an https URL with no path, trailing slash removed
  local value=${!1}
  value=${value%/}
  [ -z "$value" ] || matches "$value" '^https://[A-Za-z0-9.-]+(:[0-9]+)?$' ||
    die "$1 in $CONFIG_FILE must look like https://host, with no path."
  printf -v "$1" '%s' "$value"
}

load_config() {
  # Set before reading, so that the environment cannot fill them in.
  PROJECT_ID='' REGION=us-west1 SERVICE=email-automation
  MIN_INSTANCES=0 MAX_INSTANCES=2 CONCURRENCY=40 REQUEST_TIMEOUT=420
  BASE_URL='' TRACKING_BASE_URL='' SECRETS_FILE='' GITHUB_REPOSITORY=''
  BUDGET_AMOUNT='' TRACKER_URL='' LEGACY_KEEPALIVE_URL=''
  read_config_file

  [ -n "$PROJECT_ID" ] || die "PROJECT_ID is empty in $CONFIG_FILE.
Set it to the ID of your own Google Cloud project (deploy/gcp/README.md, step 1)."
  if looks_like_placeholder "$PROJECT_ID" || [ "$PROJECT_ID" = my-project ]; then
    die "PROJECT_ID in $CONFIG_FILE is still a placeholder. Set your own project ID."
  fi
  matches "$PROJECT_ID" '^[a-z][a-z0-9-]{4,28}[a-z0-9]$' ||
    die "PROJECT_ID in $CONFIG_FILE is not a project ID (lower case letters, digits, hyphens)."
  matches "$REGION" '^[a-z]+-[a-z]+[0-9]$' || die "REGION in $CONFIG_FILE is not a region name."
  matches "$SERVICE" '^[a-z][a-z0-9-]{2,21}[a-z0-9]$' ||
    die "SERVICE in $CONFIG_FILE must be 4 to 23 lower case letters, digits or hyphens."
  check_number MAX_INSTANCES "$MAX_INSTANCES" 1 100
  check_number MIN_INSTANCES "$MIN_INSTANCES" 0 "$MAX_INSTANCES"
  check_number CONCURRENCY "$CONCURRENCY" 1 1000
  # A send batch runs for up to 240 seconds, plus one slow send.
  check_number REQUEST_TIMEOUT "$REQUEST_TIMEOUT" 420 3600
  check_url BASE_URL
  check_url TRACKING_BASE_URL
  check_url TRACKER_URL
  check_url LEGACY_KEEPALIVE_URL
  if [ -n "$GITHUB_REPOSITORY" ]; then
    if ! matches "$GITHUB_REPOSITORY" '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$' ||
      looks_like_placeholder "$GITHUB_REPOSITORY"; then
      die "GITHUB_REPOSITORY in $CONFIG_FILE must be your owner/name, or empty."
    fi
  fi
  [ -z "$BUDGET_AMOUNT" ] || matches "$BUDGET_AMOUNT" '^[0-9]+(\.[0-9]+)?$' ||
    die "BUDGET_AMOUNT in $CONFIG_FILE must be a number, or empty."

  case $SECRETS_FILE in
    '') SECRETS_FILE="$GCP_DIR/secrets.env" ;;
    /*) ;;
    \~/*) SECRETS_FILE="$HOME/${SECRETS_FILE#??}" ;;
    *) SECRETS_FILE="$REPO_ROOT/$SECRETS_FILE" ;;
  esac

  RUNTIME_SA="$SERVICE-run@$PROJECT_ID.iam.gserviceaccount.com"
  DEPLOY_SA="$SERVICE-deploy@$PROJECT_ID.iam.gserviceaccount.com"
  BUILD_SA="$SERVICE-build@$PROJECT_ID.iam.gserviceaccount.com"
  SECRET_NAME="$SERVICE-env"
  # Where the secret appears in the container: its own folder, outside /srv.
  SECRET_MOUNT=/secrets/app.env
  QUEUE_NAME="$SERVICE-send"
  AR_REPO="$SERVICE"
  BUILD_BUCKET="$PROJECT_ID-$SERVICE-build"
  MIGRATE_JOB="$SERVICE-migrate"
}

gc() { gcloud "$@" --project="$PROJECT_ID"; }

require_gcloud() {
  need gcloud "Install the Google Cloud CLI: https://cloud.google.com/sdk/docs/install"
  ACCOUNT=$(gc auth list --filter=status:ACTIVE '--format=value(account)' | head -n 1)
  [ -n "$ACCOUNT" ] || die "gcloud is not signed in. Run: gcloud auth login"
}

read_project_number() {
  PROJECT_NUMBER=$(gc projects describe "$PROJECT_ID" '--format=value(projectNumber)') ||
    die "Cannot read project $PROJECT_ID. Check the ID, and that $ACCOUNT may use it."
  matches "$PROJECT_NUMBER" '^[0-9]+$' || die "Google returned no number for $PROJECT_ID."
}

# Without a domain of your own, the app's address is Cloud Run's "deterministic"
# URL. It can be worked out before the first deploy and does not change.
resolve_base_url() {
  [ -z "$BASE_URL" ] || return 0
  local label="$SERVICE-$PROJECT_NUMBER"
  # A tagged revision's address adds "c-1234567---" to the same DNS label.
  [ "${#label}" -le 49 ] || die "SERVICE is too long for a Cloud Run address. Shorten it."
  BASE_URL="https://$label.$REGION.run.app"
}

confirm() { # what is about to happen
  say ""
  say "$1"
  say "  Project: $PROJECT_ID"
  say "  Account: $ACCOUNT"
  say "  Region:  $REGION"
  [ "$ASSUME_YES" = 1 ] && return 0
  local answer=''
  printf 'Continue? [y/N] '
  read -r answer || true
  case $answer in
    y | Y | yes) ;;
    *) die "Stopped; nothing was changed. (--yes skips this question.)" ;;
  esac
}

# The value of a setting in the secrets file, or nothing. Never print the result.
secret_value() { # name file
  local line value=''
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line%$'\r'}
    case $line in "$1="*) value=$(unquote "${line#*=}") ;; esac
  done <"$2"
  printf '%s' "$value"
}
