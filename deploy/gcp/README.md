# Deploying to Google Cloud Run

From no Google Cloud account to a working app. The app runs on Cloud Run, the
database stays on Neon, resumes stay on Cloudflare R2 and the open-tracking
pixel runs on a Cloudflare Worker.

Moving from Render and Netlify? Read [../CUTOVER.md](../CUTOVER.md) first. It
says in which order to do these steps so that nothing breaks.

| Script | What it does |
| --- | --- |
| `deploy/gcp/setup.sh` | Prepares the project. Run again after changing secrets or settings. |
| `deploy/gcp/deploy.sh` | Builds, migrates, deploys. `--rollback` goes back. |
| `deploy/tracker.sh` | Deploys the pixel Worker and its database. |

Each script says what it is about to change and where (for Google: project,
account and region) and asks first; `--yes` skips the question. None uses or
changes your gcloud default project: every command names the one in
`config.env`. They do run as whichever account `gcloud` is signed in to.

## Before you start

On your computer: `git`, `curl`, `openssl`, the
[gcloud CLI](https://cloud.google.com/sdk/docs/install) and, for the tracker,
[Node 22](https://nodejs.org) (22.19 or later). Docker is not needed.

## 1. Create the Google Cloud project (only you can do this)

1. Sign in at <https://console.cloud.google.com/>. A new account is offered a
   90-day free trial with credit; it asks for a payment card.
2. Create a project (project picker at the top, **New project**). Copy its
   **project ID**, which may differ from its name.
3. Attach billing: **Billing** in the menu, and link the project to your billing
   account. The free tier also needs one.

> **Upgrade to a paid account before the trial ends.** After 90 days, or when
> the credit is used up, Google stops your resources. There is a 30-day grace
> period, after which they are permanently deleted. Press **Activate** in the
> console; the free tier limits still apply afterwards, and you pay only beyond
> them ([free trial](https://docs.cloud.google.com/free/docs/free-trial-faqs)).
> Put a reminder in your calendar.

## 2. Sign in

```sh
gcloud auth login
```

You do not need `gcloud config set project`.

## 3. Settings and secrets

```sh
cp deploy/gcp/config.env.example deploy/gcp/config.env
cp deploy/gcp/secrets.env.example deploy/gcp/secrets.env
chmod 600 deploy/gcp/secrets.env
```

Edit `config.env`: at least `PROJECT_ID`.

Edit `secrets.env` with the values **your current host uses** (Render: your
service, **Environment**). Both files are ignored by git. You may keep the
secrets outside the repository and set `SECRETS_FILE` in `config.env`.

- **`FERNET_KEY` must be identical to the current one.** It decrypts the Gmail
  tokens in your database. With another key every user has to connect Gmail
  again. The script never makes one up.
- `JWT_SECRET`, `INTERNAL_JOB_TOKEN` and `TRACKING_FORWARD_TOKEN` are made for
  you if left out, and written into your file.
- Addresses and modes (`BASE_URL`, `FRONTEND_URL`, `JOB_BACKEND` and so on) do
  not belong here; the script refuses them.
- One `NAME=value` per line. Values containing `$` need single quotes.

## 4. Set up the project

```sh
deploy/gcp/setup.sh
```

It enables the APIs and creates: an image repository (keeps the 3 newest
images), three service accounts, a bucket for build sources (emptied daily),
one secret, a task queue, two scheduled jobs (hourly sweep; a `/health` ping
every 5 minutes) and a budget alert. If it stops part way, fix what it says and
run it again. Until the first deploy the scheduled jobs get "not found"; that is
expected.

It ends by printing the app's address, which is
`https://SERVICE-PROJECTNUMBER.REGION.run.app`. Cloud Run also gives each
service a second address with a random part; use the first, which is the one the
app is configured with ([Cloud Run URLs](https://docs.cloud.google.com/run/docs/triggering/https-request)).

**Budget alert.** It emails the billing admins at 50, 90 and 100 percent of 1
(US dollar). It **does not cap spending**
([budgets](https://docs.cloud.google.com/billing/docs/how-to/budgets)), and
while free trial credit covers the cost it stays silent. In another currency,
set `BUDGET_AMOUNT`. If you may not manage budgets the script says so and
carries on; set one in the console under **Billing, Budgets & alerts**.

## 5. Google sign-in (only you can do this)

In the project that holds your **existing** OAuth client (Google Cloud console,
**Google Auth Platform**):

1. **Clients**, your web client, **Authorised redirect URIs**: add
   `https://YOUR-APP-ADDRESS/auth/callback`.
2. **Audience**, **Publish app** so that the status is **In production**. In
   "Testing", Gmail access expires every 7 days
   ([OAuth](https://developers.google.com/identity/protocols/oauth2)).
3. After the first deploy, sign in again and reconnect Gmail if asked.

The app asks to send mail as you, so an unverified app shows a warning and
can be used by at most 100 people in total
([publishing status](https://support.google.com/cloud/answer/15549945)).

## 6. Deploy

```sh
deploy/gcp/deploy.sh
```

Takes a few minutes: it builds the committed code on Cloud Build (nothing
uncommitted is uploaded), applies database migrations as a Cloud Run job (and
stops if they fail), deploys a new version without traffic, smoke-tests it at
its own address, then moves traffic to it.

Run the **first deploy from your computer**: making the service public needs
rights the GitHub deployer does not have.

On the very first deploy there is no older version to keep serving, so the new
one takes traffic at once. Signing in does not work on a new version's test
address; that is expected.

## 7. The tracker

```sh
cd tracker && npm ci && npx wrangler login && cd ..   # once
deploy/tracker.sh
```

It creates the D1 database (or reuses it), writes its ID to the ignored file
`tracker/wrangler.generated.jsonc`, applies migrations, deploys, sets the
secrets and checks that the pixel answers. Then, once the app works, set the
printed address as `TRACKING_BASE_URL` in `config.env` and run `deploy.sh`
again. **Sent emails keep pointing at the address they were sent with**, so keep
that Worker for as long as you want old emails tracked. More in
[../../tracker/README.md](../../tracker/README.md).

## 8. Deploy from GitHub (optional)

Set `GITHUB_REPOSITORY=owner/name` in `config.env`, run `setup.sh` again, and
run the four `gh variable set` commands it prints. They store no key: GitHub
signs in with a short-lived token that Google accepts only from the `Deploy`
workflow of that repository's `main` branch
([workload identity](https://github.com/google-github-actions/auth)).

Until `DEPLOY_ENABLED` is `true` the workflow does nothing. Afterwards each push
to `main` that passes CI is deployed. After changing `config.env`, run
`gh variable set DEPLOY_CONFIG < deploy/gcp/config.env` again. To stop
automatic deploys: `gh variable set DEPLOY_ENABLED --body false`.

Actions logs of a public repository are public. The deploy log shows the
project ID, the deployer's address and the app's address (none is a secret).

## Day to day

```sh
P=your-project-id R=us-west1 S=email-automation

# Logs: the app, then errors only, then the last migration
gcloud logging read "resource.type=cloud_run_revision AND resource.labels.service_name=$S" \
  --project=$P --limit=50 --freshness=1d --format='value(timestamp,textPayload,httpRequest.status)'
gcloud logging read "resource.type=cloud_run_revision AND resource.labels.service_name=$S AND severity>=ERROR" \
  --project=$P --limit=20 --freshness=7d
gcloud logging read "resource.type=cloud_run_job AND resource.labels.job_name=$S-migrate" \
  --project=$P --limit=50 --freshness=1d

deploy/gcp/deploy.sh             # redeploy (also makes the app read a changed secret)
deploy/gcp/deploy.sh --rollback  # back to the version before; migrations stay applied
```

**Rollback** moves traffic to the previous version's image. It does not undo
database migrations, so it is safe only if the older code works with the newer
schema. The next deploy goes forward again, so revert the bad commit first.

**Change a secret:** edit `secrets.env`, run `setup.sh`, then `deploy.sh`. The
newest version and the one before it (disabled) are kept; older ones are
destroyed.

**Pause everything** (nothing is sent, the app is closed, the Worker keeps
collecting opens and delivers them later):

```sh
gcloud scheduler jobs pause $S-sweep --location=$R --project=$P
gcloud scheduler jobs pause $S-ping --location=$R --project=$P
gcloud tasks queues pause $S-send --location=$R --project=$P
gcloud run services remove-iam-policy-binding $S --region=$R --project=$P \
  --member=allUsers --role=roles/run.invoker
```

To resume: the same with `jobs resume`, `queues resume` and
`add-iam-policy-binding`.

**Tear down.** Deleting the project removes everything in it (recoverable for 30
days). Check first that your OAuth client is not in it.

```sh
gcloud projects delete $P
cd tracker && npx wrangler delete && npx wrangler d1 delete open-tracker
```

Deleting the Worker ends open tracking for every email that points at it.

## Expected cost

About 0 at personal volume, within these monthly free allowances. Allowances
are per billing account, shared by all its projects, and can change.

| Service | Free each month | This app uses |
| --- | --- | --- |
| [Cloud Run](https://cloud.google.com/run/pricing) | 2 million requests, 180,000 vCPU-seconds, 360,000 GiB-seconds, 1 GiB egress within North America | about 9,000 pings plus your use |
| [Cloud Build](https://docs.cloud.google.com/free/docs/free-cloud-features) | 2,500 build-minutes (e2-standard-2) | a few minutes a deploy |
| [Artifact Registry](https://cloud.google.com/artifact-registry/pricing) | 0.5 GB, then about $0.10 per GiB | 3 images; may go slightly over (cents) |
| [Secret Manager](https://cloud.google.com/secret-manager/pricing) | 6 active versions, 10,000 reads | 2 versions |
| [Cloud Tasks](https://cloud.google.com/tasks/pricing) | 1 million operations | a few per send batch |
| [Cloud Scheduler](https://cloud.google.com/scheduler/pricing) | 3 jobs | 2 jobs |
| [Cloud Storage](https://docs.cloud.google.com/free/docs/free-cloud-features) | 5 GB in US regions | build sources, deleted daily |
| [Workers and D1](https://developers.cloudflare.com/workers/platform/limits/) | 100,000 requests a day, 5 cron triggers | 2 cron triggers |

Database traffic to Neon (in AWS) is internet egress and counts towards the
1 GiB; beyond it Google charges network rates.

`MIN_INSTANCES=0` (default) costs nothing while idle; the ping keeps an instance
around most of the time, but Cloud Run may still stop it, and the next visit
then waits a few seconds. `MIN_INSTANCES=1` avoids that and is billed all month:
at the listed idle rates, roughly $10 a month before any free allowance.

## Security choices and their limits

- All secrets are one Secret Manager entry, mounted as a file. Anyone who can
  read it has all of them. Only the app's service account and project owners can.
- The sweep token is stored in the Cloud Scheduler job and the queued tasks, so
  anyone who can view those in your project can trigger sends of queued mail.
- The service is public (it has its own sign-in). `/internal/*` routes are
  protected by shared tokens only.
- The GitHub deployer cannot read the secret through Secret Manager, but it can
  deploy code that runs as the app and reads it. Protect `main`.
- The version kept for `--rollback` also stays reachable at its own address
  (`https://previous---...`), with whatever flaws it had.
- Secrets are sent to Google and Cloudflare from files or standard input, never
  as command-line arguments.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| "has no billing account" | Step 1.3. |
| "Permission denied" right after `setup.sh` | New roles take a few minutes. Run it again. |
| Deploy log: "Invalid configuration" | A value in `secrets.env` is missing or wrong. Fix, `setup.sh`, `deploy.sh`. |
| 403 "Forbidden" on the app | Public access was not granted: `gcloud run services add-iam-policy-binding $S --region=$R --project=$P --member=allUsers --role=roles/run.invoker`. If your organisation forbids `allUsers`, use `gcloud run services update $S --region=$R --project=$P --no-invoker-iam-check`. |
| `redirect_uri_mismatch` | The redirect URI in step 5 must match the app's address exactly. |
| Gmail disconnects every week | The OAuth app is still in "Testing" (step 5.2). |
| Emails stay "pending" | Is the queue or sweep paused? Do the logs show 401 on `/internal/jobs/`? Run `setup.sh` then `deploy.sh` so both sides have the same token. |
| Cannot create the queue or identity pool you deleted | Google keeps deleted names reserved for days (identity pools: 30). Wait, or restore it in the console. |
| Build fails at once on a new account | Read the linked log. A new project may have no build quota in a region; ask for it under **IAM and admin, Quotas**. |
| `tracker.sh`: pixel did not answer | A new `workers.dev` address takes a few minutes. Run it again. |

## What has not been tried against a real account

The scripts are tested against stand-ins for `gcloud`, `wrangler` and `curl`,
and their flags were checked against `gcloud --help` (518) and
`wrangler --help` (4.177). No script has run against Google Cloud or
Cloudflare. In particular the first run will show whether the roles given to the
build and deploy accounts are enough; if a step is refused, the message names the
missing permission.
