#!/usr/bin/env bash
# Builds the current commit, migrates the database, and moves traffic to the new
# version once it passes a smoke test.
#
#   deploy/gcp/deploy.sh [--config FILE] [--yes] [--allow-dirty]
#   deploy/gcp/deploy.sh --rollback [REVISION]     go back; migrations stay
set -euo pipefail

# shellcheck source=../lib.sh
. "$(dirname "$0")/../lib.sh"

usage() {
  sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'
}

ALLOW_DIRTY=0
ROLLBACK=0
ROLLBACK_TO=''
while [ $# -gt 0 ]; do
  case $1 in
    --config) CONFIG_FILE=${2:?--config needs a file}; shift ;;
    --yes) ASSUME_YES=1 ;;
    --allow-dirty) ALLOW_DIRTY=1 ;;
    --rollback)
      ROLLBACK=1
      case ${2:-} in '' | -*) ;; *) ROLLBACK_TO=$2; shift ;; esac
      ;;
    -h | --help) usage; exit 0 ;;
    *) die "Unknown option $1. See --help." ;;
  esac
  shift
done

service_exists() {
  local found
  # A list, not a describe: a failure to ask must not look like "not there".
  found=$(gc run services list --region="$REGION" --filter="metadata.name=$SERVICE" \
    '--format=value(metadata.name)') || die "Could not list the Cloud Run services."
  [ -n "$found" ]
}

# "tag,url,revision,percent" for every traffic entry.
traffic() {
  gc run services describe "$SERVICE" --region="$REGION" '--flatten=status.traffic[]' \
    '--format=csv[no-heading](status.traffic.tag,status.traffic.url,status.traffic.revisionName,status.traffic.percent)'
}

serving_revision() { # traffic table
  printf '%s\n' "$1" | awk -F, '$4 + 0 > best { best = $4 + 0; revision = $3 } END { print revision }'
}

tagged() { # traffic table, tag, column
  printf '%s\n' "$1" | awk -F, -v tag="$2" -v column="$3" '$1 == tag { print $column; exit }'
}

move_traffic() { # to revision, from revision
  # "previous" is what --rollback goes back to.
  if [ -n "$2" ] && [ "$2" != "$1" ]; then
    gc run services update-traffic "$SERVICE" --region="$REGION" --update-tags="previous=$2" >/dev/null
  fi
  gc run services update-traffic "$SERVICE" --region="$REGION" --to-revisions="$1=100" >/dev/null
}

# A tagged revision stays public at its own address, old code and all. Once a
# deploy is settled only "previous" is kept, for --rollback.
remove_deploy_tags() {
  local tags
  tags=$(traffic | awk -F, '$1 ~ /^c-/ { printf "%s%s", comma, $1; comma = "," }')
  [ -z "$tags" ] ||
    gc run services update-traffic "$SERVICE" --region="$REGION" --remove-tags="$tags" >/dev/null ||
    warn "Could not remove the address of revision tags $tags. The next deploy tries again."
}

check_live() {
  curl -fsS --retry 10 --retry-delay 2 --retry-all-errors --max-time 30 -o /dev/null "$BASE_URL/health" ||
    warn "$BASE_URL/health did not answer. Look at the logs (deploy/gcp/README.md)."
}

rollback() {
  local table current target
  service_exists || die "The service has never been deployed."
  table=$(traffic)
  current=$(serving_revision "$table")
  target=${ROLLBACK_TO:-$(tagged "$table" previous 3)}
  [ -n "$target" ] || die "No earlier version is recorded. List them with
  gcloud run revisions list --service=$SERVICE --region=$REGION --project=$PROJECT_ID
then run: deploy/gcp/deploy.sh --rollback REVISION"
  [ "$target" != "$current" ] || die "$target is already serving."
  say ""
  say "Rolling back changes which code serves. It does NOT undo database migrations:"
  say "the older code runs against the newer database. It also keeps reading the"
  say "current secrets."
  confirm "Move all traffic from ${current:-nothing} to $target."
  move_traffic "$target" "$current"
  check_live
  say "Now serving $target. Running --rollback again goes forward to ${current:-the newer one}."
  say "The next deploy.sh (or GitHub deploy) replaces it, so fix or revert the code first."
}

# Only what is committed (or, when overridden, not ignored) is uploaded, so local
# secrets and virtualenvs cannot reach the build.
export_source() { # destination
  local path
  umask 022 # These modes become the files' modes in the image.
  mkdir -p "$1"
  if [ "$DIRTY" = 0 ]; then
    git -C "$REPO_ROOT" archive --format=tar HEAD | tar -xf - -C "$1"
  else
    while IFS= read -r -d '' path; do
      [ -f "$REPO_ROOT/$path" ] || continue
      mkdir -p "$1/$(dirname "$path")"
      cp "$REPO_ROOT/$path" "$1/$path"
    done < <(git -C "$REPO_ROOT" ls-files -z --cached --others --exclude-standard)
  fi
  chmod -R u+w,a+rX "$1"
}

build_image() {
  if [ "$DIRTY" = 0 ] && gc artifacts docker images describe "$IMAGE" >/dev/null 2>&1; then
    say "This commit is already built."
    return 0
  fi
  export_source "$TMP_DIR/source"
  gc builds submit "$TMP_DIR/source" \
    --config="$TMP_DIR/source/deploy/gcp/cloudbuild.yaml" \
    --substitutions="_IMAGE=$IMAGE" \
    --service-account="projects/$PROJECT_ID/serviceAccounts/$BUILD_SA" \
    --gcs-source-staging-dir="gs://$BUILD_BUCKET/source" \
    --region=global --suppress-logs ||
    die "The build failed; nothing was deployed. Its log is linked above."
}

migrate() {
  gc run jobs deploy "$MIGRATE_JOB" --region="$REGION" --image="$IMAGE" \
    --service-account="$RUNTIME_SA" --command=alembic --args=upgrade,head \
    --set-secrets="$SECRET_MOUNT=$SECRET_NAME:latest" \
    --set-env-vars="ENV_FILE=$SECRET_MOUNT" \
    --max-retries=0 --task-timeout=600s --memory=512Mi --cpu=1
  gc run jobs execute "$MIGRATE_JOB" --region="$REGION" --wait ||
    die "The migrations failed; the running app was not changed. Read why with:
  gcloud logging read 'resource.type=cloud_run_job AND resource.labels.job_name=$MIGRATE_JOB' --limit=50 --freshness=1h --project=$PROJECT_ID"
}

write_env_vars() { # file
  {
    printf "ENV_FILE: '%s'\n" "$SECRET_MOUNT"
    printf "BASE_URL: '%s'\n" "$BASE_URL"
    printf "JOB_BACKEND: 'cloud_tasks'\n"
    printf "CLOUD_TASKS_QUEUE: 'projects/%s/locations/%s/queues/%s'\n" "$PROJECT_ID" "$REGION" "$QUEUE_NAME"
    # Cloud Run's front end appends the client's address to X-Forwarded-For.
    printf "TRUSTED_PROXY: 'true'\n"
    if [ -n "$TRACKING_BASE_URL" ]; then
      printf "TRACKING_BASE_URL: '%s'\n" "$TRACKING_BASE_URL"
    fi
  } >"$1"
}

deploy() {
  local exists=0 previous='' table revision url tag flags
  if service_exists; then
    exists=1
    previous=$(serving_revision "$(traffic)")
  fi

  step "1/4 Building $IMAGE"
  build_image
  step "2/4 Migrating the database"
  migrate

  step "3/4 Deploying without traffic"
  tag="c-$SHORT"
  write_env_vars "$TMP_DIR/env.yaml"
  flags=(run deploy "$SERVICE" --region="$REGION" --image="$IMAGE"
    --service-account="$RUNTIME_SA" --env-vars-file="$TMP_DIR/env.yaml"
    --set-secrets="$SECRET_MOUNT=$SECRET_NAME:latest"
    --memory=512Mi --cpu=1 --concurrency="$CONCURRENCY" --timeout="$REQUEST_TIMEOUT"
    --min="$MIN_INSTANCES" --max-instances="$MAX_INSTANCES" --port=8080
    --cpu-throttling --cpu-boost --ingress=all --tag="$tag")
  # A new service cannot be created without traffic.
  [ "$exists" = 0 ] || flags+=(--no-traffic)
  # Making the service public needs more rights than deploying it, so it is
  # asked for only until a version is serving.
  [ -n "$previous" ] || flags+=(--allow-unauthenticated)
  gc "${flags[@]}" || die "The deploy failed; traffic was not changed."

  table=$(traffic)
  url=$(tagged "$table" "$tag" 2)
  revision=$(tagged "$table" "$tag" 3)
  [ -n "$url" ] && [ -n "$revision" ] || die "Could not find the new version's address."

  step "4/4 Smoke test of $url"
  if ! "$REPO_ROOT/.github/scripts/smoke.sh" "$url"; then
    if [ "$exists" = 0 ]; then
      die "The smoke test failed. This was the first deploy, so the new version is
already what the address serves. A 403 means public access was not granted:
  gcloud run services add-iam-policy-binding $SERVICE --region=$REGION --project=$PROJECT_ID --member=allUsers --role=roles/run.invoker
Otherwise read the logs, fix, and run this again."
    fi
    remove_deploy_tags
    die "The smoke test failed; traffic was not moved and ${previous:-nothing} still serves.
Read the logs of revision $revision (deploy/gcp/README.md)."
  fi

  move_traffic "$revision" "$previous"
  remove_deploy_tags
  check_live
  say ""
  say "Deployed $revision: $BASE_URL"
  [ -z "$previous" ] || say "To go back: deploy/gcp/deploy.sh --rollback"
  [ -n "$previous" ] || say "OAuth redirect URI: $BASE_URL/auth/callback"
}

# ---------------------------------------------------------------------------

load_config
need git "Install git."
need curl "Install curl."
if [ "$ROLLBACK" = 0 ]; then
  DIRTY=0
  [ -z "$(git -C "$REPO_ROOT" status --porcelain)" ] || DIRTY=1
  if [ "$DIRTY" = 1 ] && [ "$ALLOW_DIRTY" = 0 ]; then
    die "There are uncommitted changes. Commit them, so that the deployed image
matches a commit, or pass --allow-dirty to upload them as they are."
  fi
  SHORT=$(git -C "$REPO_ROOT" rev-parse --short=7 HEAD)
  VERSION=$(git -C "$REPO_ROOT" rev-parse --short=12 HEAD)
  if [ "$DIRTY" = 1 ]; then
    SHORT="$SHORT-dirty"
    VERSION="$VERSION-dirty-$(date +%Y%m%d%H%M%S)"
  fi
fi
require_gcloud
make_tmp
if [ "$ROLLBACK" = 1 ]; then
  rollback
  exit 0
fi
read_project_number
resolve_base_url
gc artifacts repositories describe "$AR_REPO" --location="$REGION" >/dev/null ||
  die "No image repository $AR_REPO yet. Run deploy/gcp/setup.sh first."
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/$AR_REPO/app:$VERSION"
confirm "This will build, migrate the database and deploy to $BASE_URL."
deploy
