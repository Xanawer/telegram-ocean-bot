# Operations

## Local setup

1. Install `uv`, Docker, and Python 3.12.
2. Create the bot in BotFather and copy `.env.example` to `.env` with real secrets.
3. Leave webhook variables unset for long polling.
4. Run `docker compose up --build`.

Compose runs a one-shot PostgreSQL migration before starting the bot. SQLite migrations run on startup after the volume mounts. Webhook deployments expose database-backed readiness at `GET /health` and liveness at `GET /live`. Under Compose the container always listens on 8080, and `OCEAN_PORT` selects only the published host port.

### Website during bot maintenance

Run `python -m ocean_bot.website --host 0.0.0.0 --port 8080` in the container,
with no database migration hook. This serves the tests and local history on the
same origin. Both health responses include `"service": "website"`. The webhook
is absent. Keep Telegram registration separate from website-only deployment.

## Production deployment

The [live Railway pilot](railway-pilot.md#existing-service) runs one web and
Telegram service in Amsterdam with [SQLite on a volume](#sqlite-without-replication).
Keep the volume attached and Supabase paused. The PostgreSQL and replication
procedures below apply to other configurations.
Use `python -m ocean_bot serve-webhook` where a missing domain should block startup.
Plain `serve` falls back to polling and removes the existing webhook. After registration,
`python -m ocean_bot check-webhook` is a read-only check of website, health, catalog,
menu and subscription status. It never fetches chat updates.

Set an HTTPS `OCEAN_WEBHOOK_BASE_URL` and an independent random `OCEAN_WEBHOOK_SECRET`.
Telegram requests are rejected unless the `X-Telegram-Bot-Api-Secret-Token` matches.
Store secrets in the platform secret manager. For networked databases, restrict
ingress to the application, require TLS and use a least-privilege database role.

Run exactly one migration job per release before replacing application instances. For a serverless service, set `OCEAN_RETENTION_MODE=external` and `OCEAN_WEBHOOK_SETUP_MODE=external`. Schedule exactly one daily `python -m ocean_bot retention` job with overlapping executions disabled. After the service is reachable, run `python -m ocean_bot set-webhook` as an explicit release step and verify Telegram's webhook status. The retention command emits only aggregate row counts.

For an always-on VPS deployment, the default `background` retention and `startup` webhook setup modes remain available. Do not run a scheduled retention command at the same time as the background loop.

Do not log environment variables or Telegram updates. Configure the platform to retain sanitized application error logs for no more than 30 days. Use `/live` only for process liveness and `/health` for readiness and external monitoring. Alert on failed readiness checks, repeated restarts, database exhaustion, failed scheduled jobs, and webhook delivery errors.

### SQLite without replication

With one worker and a durable mounted directory, set `OCEAN_STORAGE_MODE=local`
and `OCEAN_LOCAL_DATABASE_URL=sqlite+aiosqlite:////data/ocean-local.db`.
The application ignores the remote URL, restores the local schema before opening
the webhook and refuses startup with pending sync jobs or account deletions.
Writes stop at 90% disk use. Keep independent encrypted backups and test restores.

This mode has no replication queue. Exports and deletions apply to the current
volume. A paused remote store can still hold earlier records. Resolve access,
retention and erasure requests for those records separately. Never reconnect an
old replica by flipping a variable. First reconcile all new records and deletions
offline so old data cannot reappear.

### Optional replicated rollout for a separate installation

The local-first mode requires exactly one Railway replica and a persistent volume mounted
at `/data`. Apply `alembic upgrade head` to Supabase before deploying code that writes the
replication schema. Then set:

```text
OCEAN_LOCAL_DATABASE_URL=sqlite+aiosqlite:////data/ocean-local.db
OCEAN_STORAGE_MODE=shadow
```

Shadow startup migrates the local database, imports active Supabase assessments, mirrors
callbacks, and exercises idempotent synchronization while Supabase remains authoritative.
Observe shadow mode for at least 24 hours. Require callback acknowledgement p95 below
150 ms, next-question p95 below one second, local commit p95 below 100 ms, no revision
mismatches, and no outbox item older than 30 seconds. Switch
`OCEAN_STORAGE_MODE=authoritative` only after those gates pass.

Authoritative mode commits answers and transition analytics to SQLite before responding.
It checkpoints complete assessment snapshots after five idle seconds, at least every 30
seconds while active, and immediately on completion. A background worker batches remote
upserts and analytics every second. A Supabase outage does not interrupt active users;
alert when pending data is 15 minutes old, block new assessments after 24 hours, and stop
new writes when volume use reaches 90 percent.

### Concurrency test harness

Run the synthetic harness locally before any platform test. It uses temporary SQLite
databases and a synthetic Telegram flood limit; it never contacts Telegram or Supabase:

```text
.venv/bin/python -u scripts/load_test.py --rate 25 --duration 5 --users 200 --telegram-rate 30 --delivery-rate 25
.venv/bin/python -u scripts/load_test.py --rate 50 --duration 5 --users 200 --telegram-rate 30 --delivery-rate 25
.venv/bin/python -u scripts/load_test.py --rate 75 --duration 5 --users 200 --telegram-rate 30 --delivery-rate 25
```

Record callback p95, SQLite errors, Telegram throttles, and maximum/final sync backlog.
The delivery rate should remain below the synthetic Telegram limit when measuring
backpressure. A Railway test must use a separate staging service, persistent volume,
Supabase database, and BotFather token; do not inject synthetic updates into the
production long-polling service.

Before rollback, stop accepting callbacks and run `python -m ocean_bot sync`. Proceed only
when `remaining` and `failed` are both zero, then set `OCEAN_STORAGE_MODE=remote`. An empty
or lost authoritative volume is not an automatic failover condition: stop the bot, restore
the latest synchronized Supabase revisions to a replacement volume, verify state, and then
resume polling.

## Backup and restore

### Recovering the cold snapshot

The 12 December 2026 pre-deployment copy is stored on the persistent volume at
`/data/.ocean-recovery/2026-12-12-cold.aesgcm`. It is an encrypted SQLite copy
only. It contains neither Supabase records missing from the volume nor browser
history. The file uses AES-256-GCM with a random salt and a key derived with
scrypt from the analytics pepper in use when the snapshot was taken. Preserve
that secret separately. Never put it in terminal arguments, Git or chat.

Use an authorized [Railway volume download](https://docs.railway.com/cli/volume)
to copy the encrypted file to a private directory outside this repository. The
path relative to the volume root is `/.ocean-recovery/2026-12-12-cold.aesgcm`.
The CLI requires a running service and an authorized SSH key. From the repository,
verify the copy with the command below. It uses a hidden prompt if the original
`OCEAN_ANALYTICS_PEPPER` is absent from the process environment.

```sh
uv run scripts/restore_volume.py /secure/2026-12-12-cold.aesgcm
```

To keep an offline working copy, add `--output /secure/ocean-restore` and choose a
directory that does not exist. The script checks the authenticated contents,
replays the write-ahead log when present, and verifies integrity, foreign keys
and migration revision. Treat the recovered database as private plaintext. Check
for newer changes and erasures before any recovery. Never restore over a live
database. Retire the December snapshot by 11 January 2027 under the 30-day policy.

### Routine backups

The live SQLite pilot has one encrypted recovery copy from before launch on
the same volume. It cannot recover newer changes or a lost volume. For routine
backups, use SQLite's online backup API or stop the writer and preserve the
database and any write-ahead log together. Encrypt the copy and keep it on
independent storage with restricted access and a rolling 30-day expiry.
Test an isolated restore monthly and reconcile deletions before any recovery.
Independent scheduled backups are still outstanding for this pilot.

Take encrypted daily PostgreSQL backups with a 30-day rolling retention policy. At least monthly, restore the latest backup into an isolated database, run `alembic upgrade head`, verify user/assessment row counts, and execute a read-only export smoke test. Record the restore date, duration, and operator. Never use production bot credentials against a restored database.

## Shutdown and incidents

On shutdown, stop accepting new requests, allow in-flight handlers to finish, cancel the retention task, close Telegram sessions, and dispose database connections. Rotate the bot token, webhook secret, analytics pepper, and database credentials after suspected disclosure. Rotating the analytics pepper intentionally breaks linkage to older raw events; purge those events if linkage is no longer operationally useful.

Before public launch, complete an owner pilot and a 5-10 person pilot. Verify authoritative item wording and scoring, consent/export/deletion, restart/resume, stale callback handling, backups and restore, retention jobs, and the privacy notice's provider names and deployment region.
