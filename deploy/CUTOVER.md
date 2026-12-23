# Moving from Render and Netlify to Cloud Run

Do the steps in order. The rule behind the order: **the old code must never run
against the new database schema, or be able to send.** Allow an evening.

Between step 7 and step 12, opens of already-sent emails are not recorded.

## Before the day

- [ ] **1. Stop automatic deploys.** Merging must not deploy anything.
  - Render: service, **Settings**, **Auto-Deploy: Off**. If a Blueprint manages
    the service, also turn off the Blueprint's auto sync.
  - Netlify: **Deploys**, **Lock to stop auto publishing**. The new frontend
    cannot run there.
  - Vercel: disconnect it from the repository; it is no longer used.
  - Check: all of these show off or locked. *Undo:* turn them back on, but only
    before step 2.
- [ ] **2. Merge the stacked pull requests into `main`.** First write down the
  commit `main` is on now (`git fetch && git rev-parse origin/main`); it is the
  old code, needed to go back. Then merge in order, Phase 2 first, using
  **Create a merge commit** (not squash, which makes the later ones conflict).
  Before merging each later one: `gh pr ready NUMBER` and
  `gh pr edit NUMBER --base main`. Do not set `DEPLOY_ENABLED`.
  - Check: `git log origin/main` has every phase and CI is green; Render and
    Netlify started no deploy. *Undo:* revert the merge commits.
- [ ] **3. Prepare what does not touch production:** steps 1 to 5 of
  [gcp/README.md](gcp/README.md) (project, billing, `config.env`,
  `secrets.env` with the **same `FERNET_KEY`** and the production
  `DATABASE_URL`, `setup.sh`, redirect URI), and `npx wrangler login`.
  - *Undo:* delete the Google project.
- [ ] **4. Rehearse on a copy of the database.** In Neon create a branch
  `rehearsal` from the production branch. Put only its connection string in a
  file outside the repository:
  `echo 'DATABASE_URL=postgresql://...' > ~/rehearsal.env && chmod 600 ~/rehearsal.env`

  ```sh
  cd backend
  python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
  unset DATABASE_URL NEON_DB_URL      # they would win over the file
  export ENV_FILE=~/rehearsal.env     # without it, backend/.env is used!
  .venv/bin/alembic current           # expect 0008 or earlier
  .venv/bin/python -m app.check_templates
  .venv/bin/alembic upgrade head
  .venv/bin/alembic check             # "No new upgrade operations detected."
  unset ENV_FILE
  ```
  - Check: every command succeeds. Stop here if one does not. Production is
    untouched; delete the branch afterwards.
- [ ] **5. Fix saved templates.** `check_templates` lists, by template and user
  ID, those the new rules reject: only `{{ variables }}`, simple filters and
  `{% if %}` blocks are allowed. Edit them in the old app and run the check again
  (it only reads; you may point it at production).

## On the day

- [ ] **6. Stop sending.** Pause every campaign and wait until no send is
  running.
- [ ] **7. Cut Render off from the database, then suspend it.** A resumed
  service may start the old code, so it must have nowhere to connect.
  1. Keep a copy of the real `NEON_DB_URL` (it is in your `secrets.env`).
  2. Render, **Environment**: set `NEON_DB_URL` to
     `postgresql+asyncpg://nobody@127.0.0.1:1/blocked`, then
     **Save and deploy**.
  3. Check that the deploy is live and that the old app can no longer load your
     campaigns. If the deploy failed, the previous one (with the real URL) is
     still running: go straight on to suspend, and do not resume until step 12.
  4. **Suspend** the service.
  - *Undo:* put the real URL back, **Save and deploy**, resume.
- [ ] **8. Back up.** In Neon create a branch `cutover-point` from production
  now. Leave it untouched. Nothing can write to the database, so restoring it
  loses nothing.
- [ ] **9. Migrate and deploy.** On an up-to-date `main`:
  `deploy/gcp/deploy.sh`. It applies the migrations to production first and
  stops if they fail.
  - If the migration fails, Alembic has rolled it back or stopped part way; see
    `alembic current`, fix, run again, or go back (below).
- [ ] **10. Verify** at the new address: `/health` answers; you can sign in (the
  Gmail connection still works); contacts, templates and campaigns are there;
  automatic follow-ups are off for old campaigns. Send one email to your own
  second address, open it, and see it under **Recent opens**. Read the logs for
  errors.
- [ ] **11. Tracker, last.** In `config.env` set
  `LEGACY_KEEPALIVE_URL` to the Render address. Run `deploy/tracker.sh`, put the
  Worker's address in `TRACKING_BASE_URL`, run `deploy/gcp/deploy.sh`, then send
  and open another test email.
  - *Undo:* empty `TRACKING_BASE_URL` and deploy. Emails already sent through
    the Worker still point at it, so keep it.
- [ ] **12. Bring Render back, only for old emails' pixels.**
  1. Resume the service. It still has the blocked database URL.
  2. Check Auto-Deploy is still off, then **Manual Deploy**, **Deploy latest
     commit** (now the new code).
  3. Prove it is the new code:
     `curl -s -o /dev/null -w '%{http_code}\n' https://YOUR-RENDER-APP/api/users/settings`
     prints **401**. The old code prints 404. Do not go on with 404.
  4. In one save: add `JOB_BACKEND` = `none` and set `NEON_DB_URL` back to the
     real value, then **Save and deploy**.
  5. Check: open an email sent before the move, and see it under Recent opens.
     This instance sends nothing; Cloud Run does all sending.

## Afterwards

- [ ] Optional: turn on deploys from GitHub (gcp/README.md, step 8).
- [ ] After a few quiet days, delete the Netlify site and the Neon
  `cutover-point` and `rehearsal` branches.
- [ ] **Keep Render** as long as opens of old emails matter. When they no longer
  do, delete the service and run
  `cd tracker && npx wrangler secret delete LEGACY_KEEPALIVE_URL --config wrangler.generated.jsonc`.
  Those emails' opens are not tracked after that.

## Going back

| Where you are | How to go back |
| --- | --- |
| Up to step 6 | Resume campaigns. Production has not changed. |
| Step 7 or 8 | Real URL back into Render, **Save and deploy**, resume. |
| After step 9, problem in the new app | Prefer fixing it and deploying again. `deploy.sh --rollback` moves between Cloud Run versions only (the first deploy has none before it). |
| After step 9, back to the old host | See below. |

To return to Render after the migration:

1. Stop Cloud Run sending: the "Pause everything" commands in gcp/README.md.
   Suspend Render, or keep its URL blocked.
2. Put the database back to the old schema, **one** of:
   - `alembic downgrade 0008` (with `ENV_FILE` naming the production URL). Keeps
     contacts, campaigns and opens made since; discards the send queue, so
     unsent queued emails are not sent.
   - Restore the production branch from `cutover-point` in Neon. Exact, but
     **everything written since is lost**, including the record of emails sent,
     which the old app may then send again.
3. Render: **Manual Deploy**, **Deploy a specific commit**, the commit you wrote
   down in step 2. Then restore the real `NEON_DB_URL`, remove `JOB_BACKEND`,
   save and resume. Netlify is still locked on the old frontend.

## What cannot be undone

- Emails already sent, and the pixel address inside each. Every host or Worker
  that sent emails point at must stay up for them to be tracked.
- Anything written after a Neon branch, if you restore that branch.
- Queue state, event IDs and opens marked automatic, if you downgrade.
- Destroyed secret versions.
