# Open tracker

A Cloudflare Worker with a D1 database that serves the tracking pixel, so opens
are recorded even while the app is asleep or down.

1. A mail client loads `/track/{user_id}/{tracking_id}.gif`.
2. The Worker returns the image at once, then stores the open in D1.
3. It posts the open to the app at `/internal/opens` with a shared token.
4. If the app does not confirm it, a cron retries every 5 minutes until it does.
   The app records the time the Worker saw, and ignores an event it already has.

The Worker holds no database credentials for the app.

## Setup

`deploy/tracker.sh` does all of this when the app is deployed with
[deploy/gcp](../deploy/gcp/README.md). By hand, for an app hosted elsewhere:

Needs Node 22.19 or later (`.nvmrc`) and a Cloudflare account.

```sh
cd tracker
npm ci
npx wrangler login
npx wrangler d1 create open-tracker
```

Put the printed `database_id` into `wrangler.jsonc` in place of the zeros, then:

```sh
npm run migrate:remote
npm run deploy
npx wrangler secret put APP_URL                  # https://your-app, no path
npx wrangler secret put TRACKING_FORWARD_TOKEN   # any long random value
```

Generate the token with
`python -c "import secrets; print(secrets.token_hex(32))"`.

Then configure the app and restart it:

- `TRACKING_FORWARD_TOKEN`: the same value.
- `TRACKING_BASE_URL`: the Worker's URL, such as
  `https://open-tracker.your-subdomain.workers.dev`. Set it last: it changes
  where newly sent emails point, and sent emails cannot be changed. Keep the
  Worker's address working for as long as old emails should be tracked.

Emails already sent keep pointing at the host that sent them. To keep such a
host from sleeping, set `LEGACY_KEEPALIVE_URL` the same way; the Worker then
requests its `/health` every 10 minutes. Check the host's terms allow that.

## Local use and tests

```sh
npm test          # Vitest in the Workers runtime with a local D1
npm run lint
cp .dev.vars.example .dev.vars   # then edit it
npm run migrate:local
npm run dev       # http://localhost:8787
curl "http://localhost:8787/cdn-cgi/local/scheduled?cron=*/5+*+*+*+*"   # run the cron
```

## Checking that it works

Load a pixel (any UUID will do; the app acknowledges ids it does not know):

```sh
curl -i https://YOUR-WORKER/track/1/00000000-0000-4000-8000-000000000000.gif
npx wrangler d1 execute open-tracker --remote --command \
  "SELECT opened_at, delivered_at, attempts FROM events ORDER BY opened_at DESC LIMIT 5"
```

`delivered_at` is filled in once the app has confirmed the open. A row that
stays empty with `attempts` rising means the app is unreachable or the tokens or
`APP_URL` are wrong; `npx wrangler tail` shows the status it got. For the whole
path, send yourself an email, open it and look under Recent opens.

Waiting opens are never deleted. Delivered ones are removed after 7 days.

## Limits and abuse

The pixel is public and unauthenticated. On the free plan (limits reset at
00:00 UTC):

| Limit | Free plan |
| --- | --- |
| Worker requests | 100,000 a day |
| D1 rows written | 100,000 a day (index entries count) |
| D1 rows read | 5 million a day |
| Cron triggers | 5 per account; this uses 2 |

A stored and delivered open costs about 4 written rows. Each email keeps at most
one open per 10 seconds and 50 per 24 hours, so reloading one pixel is bounded.
Events are sent 50 at a time, up to 250 per cron run.

The caps are per email, so a flood of **made-up ids** is not stopped by them:

- About 25,000 invented ids in a day use up the D1 writes. Until the reset, new
  opens cannot be stored. They are offered to the app once and are lost if it
  does not answer. Waiting events cannot be marked delivered and are sent again
  later, which the app ignores.
- 100,000 requests of any kind use up the Worker's quota, and the pixel then
  fails to load until the reset. Those opens are lost.
- Each stored event is posted to the app, so a flood also keeps the app and its
  database awake.

If that happens, add a rate limiting rule in Cloudflare (needs a custom domain)
or the Workers rate limiting binding. Neither is set up here.
