# plutos – notes for Claude

plutos: a private finance site for one owner on their Umbrel home server. It shows net
worth (Interactive Brokers and a Bitcoin hardware wallet), a Market page, company figures
and Claude-written reads of quarterly reports. One app in its own repository (Python 3.13,
uv; React, Vite and TypeScript in `web/`). It follows athena's conventions
(`athena/docs/decisions.md`); "olymp" is the owner's name for all self-hosted apps, and
`rayzerlukas/olymp` is the Umbrel app store (manifests only, not in this repository).

The owner is a product designer, not a programmer, and communicates in German: explain
results in plain words and by what can be seen and opened. Code, comments, commit
messages and docs are in English.

## What decides
- `docs/build-plan.md` is the decided design and the build order (steps 0 to 6). Build
  only the current step; do not create tables, collectors or pages of later steps. If the
  plan seems wrong or unclear, say so; do not work around it.
- The built app is the look from now on. `design/mockup/` (17 `*.dc.html` pages) is where
  it came from: it is not updated and not code, so do not edit it. Where the mockup and
  the plan or the app differ, the plan and the app win.

## Rules that hold everywhere
- **Pull only.** No notifications of any kind.
- **Read only.** plutos never trades, never alerts and never gives buy or sell advice.
  The IBKR connection can only read; the wallet connection uses the public key only.
  Never add order placement.
- **"Not available" instead of workarounds.** Where a source does not deliver a figure,
  the page says "Not available". No per-company special cases, no calculated substitutes,
  no extra source to fill one gap.
- **By kind, never by name.** Every position is a company, a fund or Bitcoin. Code may
  branch on the kind, never on a ticker.
- **Rules first, Claude second.** Whatever a rule can compute is computed. Claude is used
  only where something has to be read or judged, with a fixed input and output layout.
- **No flags, no explainer blocks** in the pages.
- **Tests never call a real source.** They run on recorded or made-up answers, and need
  no network and no key.
- **Public repository.** This repository is public. Nothing of the owner's is in it: no
  key, account number, address or real amount, and no statement of what the owner holds.
  The owner's own configuration lives in the app's data folder, never here. Sample data,
  tests and examples are made up.

## Secrets
- Keys, tokens and the wallet's public key are typed into the Settings page and stored in
  `<data dir>/secrets.json` (`plutos.secrets`). Nowhere else: not in the repository, not
  in `.env`, not in the database, not in the olymp store.
- A saved secret never goes back to the browser in full (`is_set` and at most the last
  four characters), is never logged and never put into an error message, a run result or
  a URL. `tests/unit/test_plutos_api.py` holds this; keep it passing.
- One exception that the sources force: IBKR Flex and EODHD accept their key only as a
  parameter of the request address. The collectors therefore never log a request
  address (httpx logs from warnings up only), and they word their own errors instead of
  passing on the library's, which would contain the address. The collector tests check
  that no key reaches a run result, an error or a log; keep that for every new source.
- SEC EDGAR takes no key but wants a contact address in the `User-Agent` of every
  request. It is typed into Settings ("SEC contact") and treated like a key: sent to
  EDGAR only, never logged, never in an error or a run result, never in a file, a test
  or a command. Tests use a made-up address and never ask the real EDGAR.
- Never read a file that holds real keys (for example a `.env` outside this repository),
  and never put a real key, token, account number or the owner's e-mail address into a
  file, a command or a request. Tests and examples use made-up values.

## Structure
- `src/plutos/` – one Python package, two processes from one image:
  - `python -m plutos run`: the worker. Applies migrations, runs the scheduler
    (APScheduler) and works off queued jobs.
  - `python -m plutos web`: FastAPI JSON API under `/api` plus the built frontend.
- `plutos.db` – SQLAlchemy models and Alembic migrations. `runs` is both the job queue
  and the record of every collector and pipeline run (time, result, usage, cost).
  The System page reads only this table (`plutos.system`).
- `plutos.jobs` – what the worker can run. A job gets a `RunHandle` and reports its
  result, counters and cost through it; `plutos.worker` never lets a job crash the loop.
- `plutos.collectors` – one module per source (`flex`: the IBKR Flex report, `eodhd`:
  prices, quotes and exchange rates for the positions, plus the Market board and the
  sector funds, and as a run of its own the news filed under the tickers held or
  watched, and the search by ticker or name for the watchlist; `edgar`: SEC EDGAR, a company's tagged figures and its filings;
  `wallet`: the Bitcoin wallet, read from the owner's own Electrum server;
  `nyfed`, `bls`, `umich`, `ecb`, `eurostat`: one statistics office each, on the
  shared parts in `stats`). Each has a parser for the source's format, a
  fetch and a store; `plutos.schedule` decides once a minute which collector is due
  (keys set, not yet run for this moment; the statistics offices need no key).
  A statistics collector asks through `stats.ask`, which words every failure itself,
  and sends nothing but the request the office needs. `edgar.FIGURES` is the one list
  of accepted tags per figure, valid for all companies: a new tag goes into that list,
  never into a branch for one company. The first listed tag a company uses gives the
  figure, unless its newest period is older than the company's latest report.
  `overrides` reads
  `<data dir>/listing_overrides.yaml`, the owner's own list: the only way a line gets
  a price from another listing than ISIN plus held exchange gives. The repository
  ships an example of the layout (`config/listing_overrides.yaml`) that is never read.
  `wallet` works the wallet's addresses out of the public key typed into Settings
  (`accounts`: the accepted forms, every other one refused with a fixed sentence,
  already when it is typed in; the key arithmetic is the library `embit`), walks the
  receive and the change addresses up to 20 unused ones in a row and asks the server
  named by `PLUTOS_ELECTRUM_SERVER` over a plain TCP line (`Electrum`, `read`). No
  default and no public server; without the setting the check is never due. `store`
  keeps one row per confirmed transaction in `bitcoin_moves` (coins that arrived or
  were sent out, what they were worth at that day's price, and the cost the owner
  typed in). Rows are never deleted: `in_wallet` marks what the server no longer
  names, and a typed-in cost is never touched. Every error is one of the fixed
  sentences in the module, never the server's or the library's text, and the run
  result counts moves without an amount; `tests/unit/test_plutos_wallet.py` checks
  that no key, address or script hash reaches a result, an error or a log.
- `plutos.labels` – sector and country of a company: the two tables that turn EDGAR's
  industry code (SIC) and the code of its business address into one of the Market
  page's eleven sectors and into a country. Valid for all companies: a new code goes
  into a table, never into a branch for one company; an unknown code is "Not available"
  and named in the result of the filings run.
- `plutos.rules` – the "Definitions" of the plan as pure functions (performance chained
  day by day, added by you, paid first in first out, what moves together, a figure's
  single quarter out of sums since the start of the year, the course of a day for the
  range "1D" out of the prices every fetch stored, and for Bitcoin an arrival as a buy
  and coins sent out as a sale at the day's price, with the coins held day by day).
  Every rule
  has a hand-calculated example in `tests/unit/test_plutos_rules.py`; change both
  together.
- `plutos.portfolio` – builds every answer of the Overview, Positions and position
  pages from one `Portfolio` of plain values. `load` fills it from the database,
  `plutos.demo` from the mockup's sample data, so both go through the same code.
  Bitcoin joins through `hold_coins`, from the stored moves or from the sample ones:
  one more paper and one more line, by kind. Its value per day is worked out from the
  moves and the prices each time and not stored a second time. The page of the
  position Bitcoin has "Your stack" (`PositionOut.stack`) in place of the key figures,
  and its buys carry the arrival they belong to, so that the owner can correct the
  cost (`PUT /api/bitcoin/arrivals/{id}`, `wallet.correct`).
- `plutos.watchlist` – what is watched without being owned: the lookup at EODHD (which
  listings can be added is decided by kind and exchange, with the reason shown for the
  rest), add, remove, and the watchlist rows and the page of one watched listing, built
  from `Portfolio.watched`. Something watched gets prices and news like a position. A
  watched company is treated like one held: the filings check, the "Key figures" card
  (`Company.held` is False: no row about the owner's dividends), the next report date
  and the reads (`claude.holdings.followed` is every company held or watched; the dates
  job and the reads job take it, and a read names only positions held as connected).
  Only what needs a purchase stays empty (value, gain, dividends, buys), and nothing
  watched ever counts into net worth. The lookup and the add are the
  one place where the web process asks a source itself; each is recorded as a run.
- `plutos.backup` – the daily backup and `check`, which restores today's backup into
  an empty database, compares every table and removes the copy
  (`python -m plutos check-backup`).
- `plutos.figures` – the "Key figures" card of a company: one `Company` of plain values
  (quarters per figure, prices, dividends received), built into the six blocks with the
  latest quarter, the change on a year before or the 5-year average, and the trend.
  `load` fills it from the database, `plutos.demo` from the mockup's figures. A figure
  that cannot be built from what the company reports is `None`, never estimated.
- `plutos.market` – the same for the Market page: one `Market` of plain values (closes,
  latest quotes, statistics series), built into the board, the sectors, rates and
  inflation and the economy rows. The tiles and the sector names are fixed lists there.
- `plutos.claude` – the only way to call Claude: `ClaudeClient` wraps the `anthropic`
  SDK and records model, token usage and cost of every call into the run. Prices are in
  `plutos.claude.pricing`; a model without a price is refused before it is called.
  Before changing this, check the current SDK and prices in the official Anthropic
  documentation; do not write them from memory.
  The three Claude jobs live here, one module each: `dates` (web search on the
  organisation's own site and, for a company, the three release services in
  `dates.WIRES`, then the fixed layout; no other host is searched or accepted; the
  events of the economy calendar are the fixed list `EVENTS`), `news` (chunks of about 20 items) and `reads` (the
  results announcement and the quarterly report from EDGAR; directly for the latest
  quarter, through the Batch API for the seven before; a read is written from the
  announcement as soon as it is out and written again when the report follows, and a
  second read that fails a check leaves the first). Each answer has a `Layout`
  (a pydantic model sent as JSON schema); a declined, cut-off or non-matching answer
  fails the job and stores nothing. What a rule can check is checked in code after
  the answer: a date in the past or from a foreign address becomes "not announced", a
  read with a quote that is not in the document is rejected whole. `budget` is the
  monthly cap, asked ahead of every request.
- Every Claude job has a switch in Settings (`JobInfo.switch`), off by default. A job
  that is off is never due in `plutos.schedule` and, started by hand, fails before a
  key is read. Keep that order for every new job: switch, cap, key, request.
- `plutos.briefing` – what the dates job and the news job stored, built into "Coming
  up", the economy calendar, the next report date and the news blocks.
  `plutos.reports` – the same for the reads: the Reports page (the season, the read,
  "Do they keep their word?") and the read, outlook and connections of a position
  page, with "What changed since last quarter" and the revenue bars (`changed`,
  `revenue_bars`: rules on the stored figures and the stored reads' ranges). Both take one object of plain values, filled by `load` or by `plutos.demo`;
  neither calls Claude.
- `plutos.demo` – demo mode (`PLUTOS_DEMO=true`): the mockup's sample data behind the
  same API, read only, including dates, news and reads. It runs no job and never calls
  Claude. It is for development, tests and screenshots: there is no public demo, and
  the released stack (`docker-compose.prod.yml`) has no switch for it.
- `web/` – the frontend. `src/api/schema.d.ts` is generated from the backend, never
  edited by hand. `src/components/LineChart.tsx` is the one line chart (ranges, hover,
  two-point measuring) for every page; `src/components/rates.ts` is the geometry of
  the Market page's rate plots; `src/components/reads.ts` the words and geometry of the
  Reports page; `src/components/NewsList.tsx` the one news list for every page; `src/styles.css` holds the mockup's colours and type
  as variables.
- `tests/unit/` – unit and database tests; `tests/unit/samples/` holds the sample
  answers of the sources: IBKR's, EODHD's and SEC EDGAR's written by hand in the real
  formats with a made-up account and made-up figures, the Electrum server's made up for the published
  test wallet of BIP 84 (`electrum/make_samples.py` writes them; to be replaced by
  answers recorded for the same test wallet, never the owner's), the statistics offices' recorded from their public addresses (its
  README says which and when); `tests/scripts/` – compose files and scripts;
  `tests/e2e/` – the real image in Docker with a fake Anthropic API, a fake of the
  statistics offices (`PLUTOS_STATISTICS_BASE_URL`), a fake EODHD
  (`PLUTOS_EODHD_BASE_URL`, answering from the unit samples) and a fake Electrum
  server (`PLUTOS_ELECTRUM_SERVER`, answering from the made-up wallet in
  `tests/unit/samples/electrum`), so the stack calls no real source. Set no key there for a source without a fake.
  The Claude jobs are tested with a fake client and hand-written answers
  (`tests/unit/test_plutos_claude_jobs.py`, `test_plutos_dates.py`,
  `test_plutos_news.py`, `test_plutos_reads.py`); the e2e tests check that a fresh
  start and a start with every switch off send nothing to the fake Anthropic API.
- `checks/` (source checks) and `parked/` belong to other work: leave them alone.

## Commands
```bash
docker compose -f docker-compose.dev.yml up -d --build   # http://localhost:8090
PLUTOS_DEMO=true docker compose -f docker-compose.dev.yml up -d   # the same, sample data

uv sync
uv run pytest                 # needs the dev postgres (PLUTOS_TEST_DATABASE_URL, see README)
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pytest tests/e2e       # needs Docker; for startup, compose, Dockerfile, worker + web
uv run python -m plutos collect ibkr-flex   # one collector once, with the keys from Settings
uv run python -m plutos collect prices      # (only the owner runs these: they call the real source)
uv run python -m plutos collect filings     # SEC EDGAR, with the contact address from Settings
uv run python -m plutos collect wallet      # the owner's Electrum server (PLUTOS_ELECTRUM_SERVER)
uv run python -m plutos collect us-rate     # also us-prices-and-unemployment, consumer-mood, euro-rate, euro-inflation
uv run python -m plutos collect news        # EODHD news; and the Claude jobs: dates, news-links, reads
                                            # (each stops at once while its switch in Settings is off)
docker compose -f docker-compose.dev.yml exec worker python -m plutos check-backup
                                            # restores today's backup into an empty database and compares

cd web
npm run lint && npm run typecheck && npm test
uv run python ../scripts/export_openapi.py && npm run gen:api   # after any API change
```
Run all of them before committing. Test file names must be unique across the repository
(`test_plutos_*.py`), since tests use pytest's default import mode.

## Conventions
- Dependencies: `uv add <dep>` / `npm install <dep>`; commit `uv.lock` and
  `web/package-lock.json`.
- Keep it simple: asyncio and APScheduler, Postgres (also as the job queue), no Redis,
  Celery or Kubernetes. Three services: `postgres`, `worker`, `web`.
- Every bug found in real use gets a regression test in the earliest layer that would
  have caught it.
- Every change in behaviour, settings (`.env.example`) or setup updates README and this
  file in the same pull request.
- Times shown to the owner are in the app's time zone (`PLUTOS_TIMEZONE`), money in
  euros; Claude cost in US dollars, as billed.

## Git workflow
- Never commit or push to `main`. Work on a branch and open a pull request; lint, types
  and tests are required on `main`.
- Commit messages and PR titles: Conventional Commits with the app as scope,
  e.g. `feat(plutos): add the runs table`.
- Versions live only in git tags `vX.Y.Z`; read them via
  `plutos.common.version.app_version()`.
