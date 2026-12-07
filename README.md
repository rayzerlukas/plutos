# plutos

A private finance site for one owner on their Umbrel home server: net worth from
Interactive Brokers and a Bitcoin hardware wallet, a Market page, company figures and
Claude-written reads of quarterly reports. It only reads; it never trades, alerts or
recommends.

- The decided design and the build order: [docs/build-plan.md](docs/build-plan.md)
- The look: [design/mockup/](design/mockup/)
- Rules for working in this repository: [CLAUDE.md](CLAUDE.md)

Built so far: steps 0, 1, 3 and 4 (step 2, Bitcoin, waits for the node).

- Step 0, the foundations: the shell with its navigation, the line chart, the Settings
  page (keys of the sources), the System page (sources and runs) and the plumbing for
  Claude calls.
- Step 1, net worth and positions: the collectors for the IBKR Flex report and for
  EODHD prices and exchange rates, the rules for performance, "added by you" and
  "paid", and three pages: Overview (net worth, versus market, positions, how it
  splits), Positions (where the money sits, how it is spread, what moved net worth,
  paid and worth now, what moves together) and the page of one position (price with
  the owner's buys).
- Step 3, Market: the board (S&P 500, Nasdaq 100, a world fund, Europe, EUR / USD,
  gold, silver, Brent and Bitcoin in dollars, each with the date its value is from),
  the eleven sectors, rates and inflation for the US and the euro area, and US
  unemployment and consumer mood. The board and the sectors come from EODHD, the rest
  from five statistics offices that need no key.
- Step 4, company figures: the collector for SEC EDGAR (a company's tagged figures
  with their history, its results announcements, reports and insider filings), the
  rule that turns sums since the start of a year into single quarters, and the "Key
  figures" card on the page of one position: growth, margins, cash, balance sheet,
  valuation, shares and payouts, each with the latest quarter, the change on a year
  before and a small line over as many quarters as exist. Companies carry their size
  as a label, and the Positions page can be spread by company size.

Reports is empty. Without keys the pages say "Not available", except for the
statistics on the Market page, which the worker fetches by itself; with sample data
the pages show the mockup's values.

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

SEC EDGAR needs no key, but it refuses requests that do not name a contact address.
The address is typed into Settings ("SEC EDGAR", "Contact address") and kept like a
key; plutos sends it to EDGAR with every request and to nobody else.

## Collectors

The worker fetches by itself once the keys of a source are set in Settings; without
them it fetches nothing from that source. The statistics offices are public and need
no key, so their collectors run from the first start.

| Collector | Command | Needs | When |
|---|---|---|---|
| IBKR Flex report (positions, trades, dividends, daily stock value) | `ibkr-flex` | Flex token and Flex query id | once a day from 05:30 (`PLUTOS_FLEX_TIME`) |
| Price refresh (closes, latest prices and exchange rates for the positions; the Market board and the sector funds) | `prices` | EODHD API key | on weekdays by the interval chosen in Settings: every 15 or 60 minutes between 8:00 and 22:15, or once a day at 22:30 |
| Filings check (SEC EDGAR: for every company held, its tagged figures, results announcements, reports and insider filings) | `filings` | SEC contact address | once a day from 05:40 (`PLUTOS_EDGAR_TIME`), with a pause of a quarter of a second after every request |
| US rate (New York Fed: the effective federal funds rate) | `us-rate` | nothing | once a day from 16:30 (`PLUTOS_STATISTICS_TIME`) |
| US prices and unemployment (labour statistics office: the consumer price index, from which inflation is calculated, and the unemployment rate) | `us-prices-and-unemployment` | nothing | the same |
| Consumer mood (University of Michigan: the final monthly index) | `consumer-mood` | nothing | the same |
| Euro rate (ECB: the deposit facility rate) | `euro-rate` | nothing | the same |
| Euro inflation (Eurostat: the yearly change of the price index, data set `prc_hicp_minr`) | `euro-inflation` | nothing | the same |

Each can be run once by hand; the result is printed and shows on the System page like
any other run:

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect ibkr-flex
```

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect prices
```

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect filings
```

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect us-rate
```

The other four statistics collectors run the same way, with the command from the table.

Every line of the IBKR report is matched to a price by its ISIN and the exchange it is
held on. Where EODHD lists it under another code there,
[config/listing_overrides.yaml](config/listing_overrides.yaml) names the listing to
use. There is no automatic fallback: a line without a price shows "no price" and a
warning on the System page.

On the Market page, gold and silver have one value a day and no quote, and Brent comes
from a feed that runs about three trading days behind; every tile shows the day or the
time its value is from. A tile, a sector or a figure that no source delivered says
"Not available", and the run that came back empty is on the System page.

Company figures come from the tags a company puts on the numbers of its reports.
For every figure there is one list of accepted tags, the same for all companies
(`FIGURES` in [src/plutos/collectors/edgar.py](src/plutos/collectors/edgar.py)); the
first tag of the list that the company uses, and still used in its latest report,
gives the figure. A tag whose newest period is older than the company's latest report
is passed over. A figure reported under none of the accepted tags says "Not
available", and so does the whole "Key figures" card for a fund or for a company that
files no tagged quarterly figures. Figures are shown for single quarters in the
currency the company reports in; a company's size is its market value in dollars
(share price times shares outstanding).

## Develop

Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 24 for the frontend.

```bash
uv sync
docker compose -f docker-compose.dev.yml up -d postgres   # database for the tests
export PLUTOS_TEST_DATABASE_URL=postgresql+asyncpg://plutos:plutos@localhost:5442/plutos_test
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pytest tests/e2e    # the real image in Docker, with a fake Claude API and fake statistics offices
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
tested against sample answers ([tests/unit/samples/](tests/unit/samples/)). Those of
IBKR, EODHD and SEC EDGAR are written by hand in the sources' formats, with a made-up
account and numbers; those of the statistics offices are their real public answers,
recorded once.
Settings of the processes are listed in [.env.example](.env.example).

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
