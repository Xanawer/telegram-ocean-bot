# OCEAN pilot on Railway

## Existing service

On 12 December 2026 the [OCEAN website](https://telegram-ocean-bot-production.up.railway.app/)
and [Telegram bot](https://t.me/ocean_trident_personality_bot) went live on one
always-on Railway Hobby service in Amsterdam. Both offer three Big Five forms
and Interpersonal Style. Web answers and results stay in the browser.

**Keep this deployment in `local` mode with one replica.** Telegram records live
in `/data/ocean-local.db` on the existing 500 MB volume. The previous bot used
`authoritative` mode. The Supabase project in Mumbai remains paused. Records
held only there are unavailable through this bot, including for export and
deletion. New changes on Railway are never queued for Supabase. Reconcile
records and erasures offline before considering any future synchronization.

The combined app reopened SQLite after a controlled restart. The public
health routes, page, assets and four questionnaires matched the tested build.
The webhook rejected an unsigned request and accepted an authenticated event
without a recipient. Telegram confirmed the expected URL, message and button
subscriptions, six menu commands, an empty queue and no recent delivery error.
The owner walkthrough below covers the remaining real chat checks.

The [maintenance website](operations.md#website-during-bot-maintenance) also
serves the forms but does not run Telegram or access a database. In that mode
`/live` and `/health` include `"service": "website"` and `check-webhook` reports
`website_only=true` and `ready=false`.

The stopped SQLite database was encrypted and restored on an isolated working
copy. Integrity and foreign keys passed at revision `7c8d9e0f1a2b`. There were
no queued writes or pending deletions. The recovery copy is on the same volume.
It protects against a bad release but cannot recover a lost volume. See
[snapshot recovery](operations.md#recovering-the-cold-snapshot). Railway listed
no provider backups and its backup controls requested a Pro upgrade.

The first combined release was uploaded from an allowlisted local build.
For GitHub deployments, verify that Railway is building the intended commit
on `main`. Older builds that predate `local` mode cannot open the active store.
Keep the current volume mounted and check the service after each deployment.

### Before recovery or migration

- Keep the volume attached in its current region. [Changing the region](https://docs.railway.com/deployments/regions)
  also migrates attached storage. Verify the existing storage mode and database
  before applying defaults for a new pilot.
- With the owner's approval, confirm all writers are stopped, then preserve a
  copy using [Railway's volume tools](https://docs.railway.com/cli/volume) where
  available. Use encrypted storage outside the repository. For SQLite, keep the
  [write-ahead log](https://sqlite.org/wal.html) with the database. Inspect a
  working copy for pending sync or deletion jobs. Keep the original untouched.
- Verify the remote database backup and reconcile any pending writes before
  switching modes. If backup access is unavailable, resolve it before migration.
  A volume copy alone will not protect records stored in an external database.
- Verify the release source contains the four questionnaires and web assets.
  The dashboard's GitHub deploy action builds the linked repository. It cannot
  pick up uncommitted local edits or the local pilot ZIP.

## Before changing a service

1. Authenticate with `railway login` and verify the linked project, environment,
   service, existing workers, region, domain, monthly spend and backup plan.
   Use `railway status` and the dashboard. Avoid dumping service variables.
2. Check whether an existing bot uses polling, a webhook, Supabase or a local volume.
   Preserve the bot identity, database and analytics pepper. A blank webhook URL
   cannot tell you whether a poller is running. Drain and verify pending local writes
   using the [operations guide](operations.md) before switching storage modes.
3. For new paid resources, confirm the budget and set a spend alert. A working
   estimate is US$10–15/month plus backup storage. Verify [usage rates](https://docs.railway.com/pricing/plans)
   and actual consumption. This estimate is neither a quote nor a cap.
4. Start with a separate staging token and disposable records where available.
   Keep existing traffic on its current version until the new app passes readiness.

## Service settings

Build the repository root with `Dockerfile`. Use the service settings below or
reconcile them with [Railway Infrastructure as Code](https://docs.railway.com/infrastructure-as-code)
if the project already manages resources there. Import existing configuration and
review the plan before applying changes to a shared project.

| Setting | Pilot value |
| --- | --- |
| Region and replicas | Amsterdam for the existing volume. One replica, sleeping disabled. |
| [Start command](https://docs.railway.com/deployments/start-command) | `/app/docker/entrypoint.sh serve-webhook` |
| [Deployment health check](https://docs.railway.com/deployments/healthchecks) | `/health` with a 120-second timeout |
| Public networking | HTTPS domain for the application, target port `8080` |
| Database | Existing pilot uses SQLite on `/data`. For separate PostgreSQL installations use a private address, TLS and a dedicated runtime role. |
| Logs | Sanitized error logs retained for at most 30 days |

Set these **service variables** in the platform. Keep secrets out of the image,
source tree, command history and support messages.

| Variable | Value |
| --- | --- |
| `PORT` and `OCEAN_PORT` | `8080` |
| `OCEAN_STORAGE_MODE` | `remote` for fresh PostgreSQL, `authoritative` for an existing synchronized volume, or `local` for an independent volume |
| `OCEAN_LOCAL_DATABASE_URL` | `sqlite+aiosqlite:////data/ocean-local.db` when using the persistent volume |
| `OCEAN_RETENTION_MODE` | `background` with one replica and no duplicate retention job |
| `OCEAN_WEBHOOK_SETUP_MODE` | `external` so starting the app leaves Telegram registration unchanged |
| `OCEAN_WEBHOOK_BASE_URL` | Public HTTPS origin only, e.g. `https://example.com`. The app appends `/telegram/webhook`. |
| `OCEAN_WEBHOOK_SECRET` | Independent random URL-safe secret, 32–256 characters. [Telegram requirements](https://core.telegram.org/bots/api#setwebhook) |
| `OCEAN_BOT_TOKEN` | BotFather token for the intended environment |
| `OCEAN_DATABASE_URL` | PostgreSQL connection URL for the runtime role. Unused in `local` mode. |
| `OCEAN_ANALYTICS_PEPPER` | Stable independent high-entropy secret, at least 16 characters |
| `OCEAN_ADMIN_USER_ID` | Owner’s numeric Telegram ID |
| `OCEAN_PRIVACY_CONTACT` | Monitored privacy contact |
| `OCEAN_DATA_LOCATION` | Public provider and region description for `/privacy`. Mention any unavailable historical data. |

## Release and verify

1. Take an encrypted backup and test a restore in isolation. Check the migration
   revision against the intended release. For PostgreSQL, apply `/app/docker/migrate.sh` once
   using the migration role in a one-off job on the private network. A
   [pre-deploy command](https://docs.railway.com/deployments/pre-deploy-command)
   also works if roles are isolated. Keep schema privileges out of the serving process.
   In `local` mode the hook skips PostgreSQL. SQLite migrations run after the volume
   mounts, before retention or any synchronization begins.
2. Deploy and verify that `/live` and `/health` return `{"status":"ok"}`, and
   that `/` and `/questionnaires.json` serve the expected catalog. Confirm SSL
   and the intended origin. A new domain gives browsers a separate local history.
3. Stop any competing poller for the token. In the running application environment,
   register the webhook once after cutover approval, then check it.

   ```sh
   /app/.venv/bin/python -m ocean_bot set-webhook
   /app/.venv/bin/python -m ocean_bot check-webhook
   ```

   The first command sets the menu, subscribes to messages and button presses
   and preserves pending updates. The second only reads the public endpoints,
   webhook metadata and menu. It returns exit status 1 on a mismatch, unreachable
   endpoint, pending updates or a delivery error within ten minutes. Retry after a
   short queue drains. It cannot establish that the secret matches on both ends.
4. Verify a live button press with the owner. Monitor `/health` and delivery
   failures continuously. Keep daily encrypted backups for 30 days and test a
   restore monthly. Use independent backups when [Railway snapshots](https://docs.railway.com/volumes/backups)
   are unavailable or their retention differs. Publish verified processors, region and contact in the
   [privacy notice](privacy.md) before public access.
5. If a release fails before registration, keep the previous process serving.
   After cutover, restore a working release that understands every stored scale,
   re-register the correct URL if needed, then repeat checks. Older builds that
   only understand the five trait IDs may fail to load interpersonal records.
   Preserve those records and the database. Never run polling and a webhook
   for the same token together.

## Owner walkthrough and small pilot

Use a dedicated test account. `/delete_me` removes **all** that account’s bot records.
Do not run the deletion steps on an account that contains results to keep.

- [ ] Run `/start`, check the 13+ consent message and `/privacy`, then choose Quick.
- [ ] Answer, go Back, revise, close the chat and resume with `/test` after a restart.
- [ ] Finish Quick. Open Everyday examples and use `/results` to revisit the summary.
- [ ] Start Interpersonal Style, end it, then keep and delete the cancelled test.
      Confirm Quick is still available. Complete a fresh 32-item run and open its eight scores.
- [ ] Check Detailed and the facet form, including the mood and voting notice.
      Check the 30 facet explanations and all buttons on a phone.
- [ ] Verify `/export`, a single result deletion, `/delete_me` and an empty re-export.
      Remove the test downloads. Check separately that browser history stays local.
- [ ] Verify backup recovery, retention and restarted service health before invitations.

With the owner’s approval, invite 5–10 volunteers. Ask which option they chose,
where the wording or controls slowed them down and whether they could explain
a result in their own words. Collect timings and usability feedback. Avoid asking
for answers, scores, Telegram IDs or screenshots of personal results.
