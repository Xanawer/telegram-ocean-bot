# OCEAN for the web and Telegram

OCEAN offers four English-language self-reflection tests for people aged 13 or older.
Results are unsuitable for diagnosis, hiring or assessing relationships.

| What do you want to explore? | Test | Questions | Estimated time |
| --- | --- | ---: | ---: |
| A first look in chat | Big Five · Quick | 20 | 3–5 min |
| A general profile, recommended on the web | Big Five · Detailed | 50 | 8–12 min |
| Differences within a trait, including mood and voting items | Big Five · Facet profile | 120 | 18–25 min |
| How you act around other people | Interpersonal Style | 32 | 5–8 min |

## Features

- Exact, checksummed IPIP item text and scoring keys
- Raw 1-5 averages for Openness, Conscientiousness, Extraversion, Agreeableness, and Neuroticism
- IPIP-NEO-120 facet means for six facets within each OCEAN domain
- Eight separate interpersonal scores, an interactive chart on the web and everyday examples on both clients
- Consent gate, one resumable active assessment, Back and Cancel controls, and 30-day expiry
- Persistent results, JSON export, individual result deletion, and complete account deletion
- Persistent SQLite storage on one Railway volume, with optional Supabase synchronization
- Telegram-only pseudonymous operational analytics with a 90-day raw retention limit
- Allowlisted aggregate `/admin_stats`
- Local long polling and authenticated production webhooks with `/live` and database-backed `/health`

Population percentiles are intentionally unavailable until a compatible, documented benchmark dataset is installed. The bot never labels results as Singapore norms.

## Webpage

With Python 3.12 and `uv` installed, run the website locally without a bot token,
database, or frontend build.

```bash
uv run python -m ocean_bot.website
```

Open [the local preview](http://127.0.0.1:8080/). Use `--port 8473` to pick a
different port. Webhook deployments serve the same page at `/` alongside the
existing Telegram and health endpoints. Long polling stays independent.

Try the sample results or [explore an example Social style chart](http://127.0.0.1:8080/#social).
Use the response buttons or keys 1–5. After consent, unfinished tests and completed
results are saved in this browser, separately from Telegram. The page scores answers
locally and only fetches the public catalog and site assets. See [privacy](docs/privacy.md)
for retention and removal details.

The Python test suite also compares the browser and Python scores when Node.js is
available. Newsreader and DM Sans are served locally with their SIL Open Font
Licenses in [the assets directory](src/ocean_bot/web/assets/).

## Instruments

All four questionnaires use [public-domain IPIP material](https://ipip.ori.org/).

- [Mini-IPIP](https://ipip.ori.org/MiniIPIPKey.htm) covers four items per trait.
- The [50-item form](https://ipip.ori.org/new_ipip-50-item-scale.htm) uses the
  [10-item scales](https://ipip.ori.org/newBigFive5broadKey.htm). We invert
  Emotional Stability item by item to report Neuroticism.
- [Johnson’s IPIP-NEO-120 key](https://ipip.ori.org/30FacetNEO-PI-RItems.htm)
  identifies the four items and scoring directions for each of the 30 facets.
- The [32-item IPIP Interpersonal Circumplex](https://ipip.ori.org/newIPIP-IPCSurvey.htm)
  has [eight four-item scales](https://ipip.ori.org/newIPIP-IPCScoringKey.htm).
  All items are positively keyed. The [methodology](docs/ocean-product-review.md#interpersonal-style-scoring)
  maps the codes in exported scores to their display names.

Each score is a 1–5 mean. Both clients choose a written example for values below
2.5, between 2.5 and 3.5 inclusive, or above 3.5. These cut points only select
the example. They have no effect on scoring or storage and carry no normative meaning.

See the [instrument, Telegram and hosting review](docs/ocean-product-review.md)
for the scoring checks, administration differences and pilot recommendations.

## Development

Requires Python 3.12 and `uv`.

```bash
uv sync
cp .env.example .env
OCEAN_DATABASE_URL=sqlite+aiosqlite:///local.db uv run alembic upgrade head
uv run pytest -q
uv run mypy src/ocean_bot
uv run ruff check src tests migrations
uv run python -m ocean_bot serve
uv run python -m ocean_bot --help
```

For a single volume without replication, use `OCEAN_STORAGE_MODE=local` with an
absolute SQLite path. Read the [storage and recovery notes](docs/operations.md)
before changing modes on an existing deployment. `OCEAN_STORAGE_MODE=shadow` mirrors production
traffic into a migrated SQLite database on a persistent volume while Supabase remains
authoritative. After the shadow acceptance gates pass, switch to `authoritative`; use
`python -m ocean_bot sync` to drain pending revisions before rollback or maintenance.

Leave `OCEAN_WEBHOOK_BASE_URL` unset for long polling. Serverless deployments can run one-shot `retention` and `set-webhook` commands; see the operations guide for the required external modes. For PostgreSQL development and the complete application stack, fill in `.env` and run:

```bash
docker compose up --build
```

## Operations and privacy

For a small pilot, follow the [Railway deployment and verification guide](docs/railway-pilot.md).
Start with `python -m ocean_bot serve-webhook` to require webhook configuration.
Run `python -m ocean_bot check-webhook` to check the public endpoints and Telegram
settings without consuming updates. Use a separate test identity for the live walkthrough.

See [docs/operations.md](docs/operations.md) for deployment, backup/restore, shutdown, and launch gates. See [docs/privacy.md](docs/privacy.md) for data categories, purposes, retention, access, and deletion. The full product contract and exclusions are in [docs/spec.md](docs/spec.md).

This is a free personal project. It has no payments, ads, AI interpretation, diagnosis, reminders, leaderboards or public profiles.
