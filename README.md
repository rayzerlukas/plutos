# plutos

A private finance site for one owner on their Umbrel home server: net worth from
Interactive Brokers and a Bitcoin hardware wallet, a Market page, company figures and
Claude-written reads of quarterly reports. It only reads; it never trades, alerts or
recommends.

- The decided design and the build order: [docs/build-plan.md](docs/build-plan.md)
- The look: [design/mockup/](design/mockup/)
- Rules for working in this repository: [CLAUDE.md](CLAUDE.md)

Built so far: steps 0 and 1.

- Step 0, the foundations: the shell with its navigation, the line chart, the Settings
  page (keys of the sources), the System page (sources and runs) and the plumbing for
  Claude calls.
- Step 1, net worth and positions: the collectors for the IBKR Flex report and for
  EODHD prices and exchange rates, the rules for performance, "added by you" and
  "paid", and three pages: Overview (net worth, versus market, positions, how it
  splits), Positions (where the money sits, how it is spread, what moved net worth,
  paid and worth now, what moves together) and the page of one position (price with
  the owner's buys).

Reports and Market are empty. Without keys the pages say "Not available"; with sample
data they show the mockup's positions.

## Run it on this machine

Needs Docker.

```bash
docker compose -f docker-compose.dev.yml up -d --build
```

Then open <http://localhost:8090>. Three services start: `postgres`, `worker`
(scheduled and queued jobs) and `web` (API and frontend). The site has no login of its
own and is published on this machine only.

With sample data, no key needed (nothing can be changed in this mode):

```bash
PLUTOS_DEMO=true docker compose -f docker-compose.dev.yml up -d --build
```

Stop it with `docker compose -f docker-compose.dev.yml down`. Keys typed into Settings
and the database stay in Docker volumes and are there again at the next start;
`down -v` deletes them.

## Keys

Keys are typed into the Settings page and stored in the app's data directory
(`secrets.json`, in the `app-data` volume). They are never in this repository or in a
`.env` file, the page never shows a saved key again (only that it is set and, for long
keys, its last four characters), and nothing writes them to a log.

## Collectors

The worker fetches by itself once the keys of a source are set in Settings; without
them it fetches nothing.

| Collector | Needs | When |
|---|---|---|
| IBKR Flex report (positions, trades, dividends, daily stock value) | Flex token and Flex query id | once a day from 05:30 (`PLUTOS_FLEX_TIME`) |
| Price refresh (closes, latest prices, exchange rates from EODHD) | EODHD API key | on weekdays by the interval chosen in Settings: every 15 or 60 minutes between 8:00 and 22:15, or once a day at 22:30 |

Each can be run once by hand; the result is printed and shows on the System page like
any other run:

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect ibkr-flex
```

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect prices
```

Every line of the IBKR report is matched to a price by its ISIN and the exchange it is
held on. Where EODHD lists it under another code there,
[config/listing_overrides.yaml](config/listing_overrides.yaml) names the listing to
use. There is no automatic fallback: a line without a price shows "no price" and a
warning on the System page.

## Develop

Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 24 for the frontend.

```bash
uv sync
docker compose -f docker-compose.dev.yml up -d postgres   # database for the tests
export PLUTOS_TEST_DATABASE_URL=postgresql+asyncpg://plutos:plutos@localhost:5442/plutos_test
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pytest tests/e2e    # the real image in Docker, with a fake Claude API
```

```bash
cd web
npm ci
npm run lint && npm run typecheck && npm test
npm run dev      # frontend with hot reload; API calls go to localhost:8090
```

Without Node on the machine, the same through Docker:

```bash
docker run --rm -v "$PWD/web":/web -w /web node:24-alpine sh -c "npm ci && npm run lint && npm run typecheck && npm test"
```

After a change to the API, generate the frontend's types again and commit the result:

```bash
uv run python scripts/export_openapi.py && (cd web && npm run gen:api)
```

Tests never call a real source and need no key and no network: the collectors are
tested against sample answers written by hand in the sources' formats
([tests/unit/samples/](tests/unit/samples/), made-up account and numbers). Settings of
the processes are listed in [.env.example](.env.example).

## Layout

| Path | What |
|---|---|
| `src/plutos/` | The Python package: worker, collectors, rules, API, database, Claude client, demo data |
| `config/` | Small data files that ship with the image (`listing_overrides.yaml`) |
| `web/` | The frontend (React, Vite, TypeScript) |
| `tests/` | `unit/` (with database), `scripts/` (compose files), `e2e/` (Docker) |
| `docker-compose.dev.yml` | This machine, built from the working copy |
| `docker-compose.prod.yml` | The released image, as the Umbrel app runs it |
| `design/mockup/` | The design reference |
| `docs/build-plan.md` | The plan |
| `checks/` | Scripts that checked the sources (their fetched data is not in git) |
