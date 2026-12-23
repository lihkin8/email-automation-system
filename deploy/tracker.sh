#!/usr/bin/env bash
# Deploys the open-tracking Worker and its D1 database to Cloudflare. Safe to run
# again. Needs Node 22.19 or later and `npx wrangler login` done once.
#
#   deploy/tracker.sh [--config FILE] [--yes]
set -euo pipefail

# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"

usage() {
  sed -n '2,5p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case $1 in
    --config) CONFIG_FILE=${2:?--config needs a file}; shift ;;
    --yes) ASSUME_YES=1 ;;
    -h | --help) usage; exit 0 ;;
    *) die "Unknown option $1. See --help." ;;
  esac
  shift
done

TRACKER_DIR="$REPO_ROOT/tracker"
GENERATED="$TRACKER_DIR/wrangler.generated.jsonc"
DATABASE=open-tracker
PLACEHOLDER_ID=00000000-0000-0000-0000-000000000000
WRANGLER=${WRANGLER:-./node_modules/.bin/wrangler}

# CI=true: wrangler asks no questions and never edits wrangler.jsonc.
wr() { (cd "$TRACKER_DIR" && CI=true "$WRANGLER" "$@"); }

database_id() {
  wr d1 list --json </dev/null | node -e '
    let text = "";
    process.stdin.on("data", (chunk) => (text += chunk)).on("end", () => {
      const found = JSON.parse(text).find((db) => db.name === process.argv[1]);
      process.stdout.write(found ? String(found.uuid) : "");
    });
  ' "$DATABASE"
}

put_secret() { # name, value on stdin
  wr secret put "$1" --config "$GENERATED" >/dev/null
}

load_config
need node "Install Node 22 (https://nodejs.org), which wrangler needs."
node -e 'const [a, b] = process.versions.node.split(".").map(Number);
         process.exit(a > 22 || (a === 22 && b >= 19) ? 0 : 1)' ||
  die "The tracker needs Node 22.19 or later, and this is $(node --version).
Switch with your version manager (tracker/.nvmrc), or run:
  npx -p node@22 -- bash deploy/tracker.sh"
need curl "Install curl."

[ -f "$SECRETS_FILE" ] || die "No secrets file at $SECRETS_FILE. Run deploy/gcp/setup.sh first."
token=$(secret_value TRACKING_FORWARD_TOKEN "$SECRETS_FILE")
[ -n "$token" ] || die "TRACKING_FORWARD_TOKEN is not in $SECRETS_FILE yet. Run deploy/gcp/setup.sh."

if [ -z "$BASE_URL" ]; then
  require_gcloud
  read_project_number
  resolve_base_url
fi

if [ "$WRANGLER" = ./node_modules/.bin/wrangler ] && [ ! -x "$TRACKER_DIR/node_modules/.bin/wrangler" ]; then
  need npm "It comes with Node."
  step "Installing the tracker's packages"
  (cd "$TRACKER_DIR" && npm ci)
fi

step "Cloudflare account"
# Only the --json form exits with an error when signed out.
wr whoami --json </dev/null >/dev/null ||
  die "wrangler is not signed in. Run: cd tracker && npx wrangler login"
wr whoami </dev/null
say ""
say "This will deploy the Worker 'open-tracker' with its D1 database '$DATABASE'."
say "  Opens are forwarded to: $BASE_URL"
if [ "$ASSUME_YES" != 1 ]; then
  answer=''
  printf 'Continue? [y/N] '
  read -r answer || true
  case $answer in y | Y | yes) ;; *) die "Stopped; nothing was changed. (--yes skips this question.)" ;; esac
fi
make_tmp

step "Database"
id=$(database_id) || die "Could not list the D1 databases."
if [ -z "$id" ]; then
  wr d1 create "$DATABASE" --location=wnam </dev/null
  id=$(database_id) || die "Could not list the D1 databases."
fi
matches "$id" '^[0-9a-f-]{36}$' || die "Could not find the ID of the D1 database '$DATABASE'."

# A copy of the tracked configuration with the real ID, ignored by git.
sed "s/$PLACEHOLDER_ID/$id/" "$TRACKER_DIR/wrangler.jsonc" >"$GENERATED"
grep -q "\"database_id\": \"$id\"" "$GENERATED" ||
  die "tracker/wrangler.jsonc no longer holds the placeholder database_id $PLACEHOLDER_ID."

step "Migrations"
wr d1 migrations apply "$DATABASE" --remote --config "$GENERATED" </dev/null

step "Worker"
wr deploy --config "$GENERATED" </dev/null | tee "$TMP_DIR/deploy.log"

step "Secrets"
# Through stdin: printf is part of the shell, so no value is on a command line.
printf '%s' "$BASE_URL" | put_secret APP_URL
printf '%s' "$token" | put_secret TRACKING_FORWARD_TOKEN
if [ -n "$LEGACY_KEEPALIVE_URL" ]; then
  printf '%s' "$LEGACY_KEEPALIVE_URL" | put_secret LEGACY_KEEPALIVE_URL
fi

url=$TRACKER_URL
[ -n "$url" ] ||
  url=$(grep -o 'https://[A-Za-z0-9.-]*\.workers\.dev' "$TMP_DIR/deploy.log" | head -n 1) || true
[ -n "$url" ] || die "Deployed, but wrangler printed no address. Set TRACKER_URL in $CONFIG_FILE and run again."

step "Checking the pixel at $url"
# HEAD: the same answer as a real load, without recording an open.
pixel="$url/track/1/00000000-0000-4000-8000-000000000000.gif"
pixel_answers() {
  local got
  got=$(curl -sS --head --max-time 10 -o /dev/null -w '%{http_code} %{content_type}' "$pixel") || return 1
  [ "$got" = "200 image/gif" ]
}
retry pixel_answers || die "The pixel did not answer at $pixel.
A new workers.dev address can take a few minutes; run this again."

say "The tracker is up: $url"
if [ "$TRACKING_BASE_URL" != "$url" ]; then
  say ""
  say "Last step, once the app works: set this in deploy/gcp/config.env and deploy again."
  say "  TRACKING_BASE_URL=$url"
  say "It changes where newly sent emails point, and sent emails cannot be changed."
fi
