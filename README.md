# plutos

A private finance site for one owner on their Umbrel home server: net worth from
Interactive Brokers and a Bitcoin hardware wallet, a Market page, company figures and
Claude-written reads of quarterly reports. It only reads; it never trades, alerts or
recommends.

- The decided design and the build order: [docs/build-plan.md](docs/build-plan.md)
- The look: the app itself in demo mode; [design/mockup/](design/mockup/) is the first
  design it was built from and is not updated
- Rules for working in this repository: [CLAUDE.md](CLAUDE.md)

Built so far: steps 0 to 5, two parts of step 6 and step 7. Step 2, Bitcoin, is built
on made-up answers of an Electrum server; the check against the owner's own node is
still to come.

- Step 0, the foundations: the shell with its navigation, the line chart, the Settings
  page (keys of the sources), the System page (sources and runs) and the plumbing for
  Claude calls.
- Step 1, net worth and positions: the collectors for the IBKR Flex report and for
  EODHD prices and exchange rates, the rules for performance, "added by you" and
  "paid", and three pages: Overview (net worth, versus market, positions, how it
  splits), Positions (where the money sits, how it is spread, what moved net worth,
  paid and worth now, what moves together) and the page of one position (price with
  the owner's buys).
- Step 2, Bitcoin: the wallet check, which works the wallet's addresses out of its
  public key and asks the owner's own Electrum server for their transactions; Bitcoin
  as a position in net worth, its history, "paid" and performance; and the page of the
  position Bitcoin, with the coins that arrived and a field to type in what each
  arrival really cost. See "Bitcoin" below.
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
  before and a small line over as many quarters as exist. Companies carry their
  sector, country and size as labels, and the Positions page can be spread by each.

- Step 5, the Claude jobs: the dates job (the next report date of every company held
  and the dates of the economy calendar, each firm with its source or "Not
  announced"), the news collector and the news job (which positions an item is really
  about, what happened and why it matters) and the reads job (a company's results
  announcement and quarterly report read into the fixed layout of the Reports page,
  every statement with the words it came from). They show as "Coming up" and "News and
  drivers" on the Overview, the economy calendar and "News that affects everything" on
  Market, the next report date, the read, the outlook and the connected positions on
  the page of one position, and the Reports page. Every job has a switch in Settings
  and is off until the owner switches it on; see "Claude jobs" below.
- Step 6, two parts of it: the watchlist (a listing is found by ticker or name at
  EODHD, picked and watched; it gets prices, news and a page of its own, and never
  counts into net worth) and the check that a backup can be played back; see
  "Watchlist" and "Backups" below. Still open in step 6: the phone layout.
- Step 7, what the owner confirmed after the first six steps: a looked-up date counts
  only from the organisation's own site or one of three release services; the range
  "1D" shows the course of the day; the US rate is the Fed's target range; prices are
  fetched at the weekend too, for what trades then; a company's sector and country
  come from SEC EDGAR's codes through one table; the balance sheet block is wider and
  has the current ratio; a read is written from the results announcement and again
  with the report; a watched company is treated like one held (key figures, next
  report date, reads) except for what needs a purchase; the latest read shows what
  changed since last quarter and the revenue of eight quarters as bars; and sample
  data is for development and tests only.

Without keys the pages say "Not available", except for the statistics on the Market
page, which the worker fetches by itself; with sample data the pages show the mockup's
values.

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

Sample data is for development and tests only. plutos is not shown in public, and the
released stack (`docker-compose.prod.yml`) has no switch for it.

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

The Bitcoin wallet's public key is typed into Settings too ("Bitcoin node", "Wallet
public key") and kept like a key. So is everything worked out from it: no address of
the wallet is ever shown, logged, stored or put into an error or a run result. They go
to the owner's own Electrum server and to nobody else. A private key is refused.

## Collectors

The worker fetches by itself once the keys of a source are set in Settings; without
them it fetches nothing from that source. The statistics offices are public and need
no key, so their collectors run from the first start.

| Collector | Command | Needs | When |
|---|---|---|---|
| IBKR Flex report (positions, trades, dividends, daily stock value) | `ibkr-flex` | Flex token and Flex query id | once a day from 05:30 (`PLUTOS_FLEX_TIME`) |
| Price refresh (closes, latest prices and exchange rates for the positions and for what is watched; the Market board and the sector funds) | `prices` | EODHD API key | every day by the interval chosen in Settings: every 15 or 60 minutes between 8:00 and 22:15, or once a day at 22:30. On Saturdays and Sundays the first run of the day is a whole one and the later ones fetch only what trades at the weekend (Bitcoin) |
| Filings check (SEC EDGAR: for every company held or watched, its tagged figures, results announcements, reports and insider filings) | `filings` | SEC contact address | once a day from 05:40 (`PLUTOS_EDGAR_TIME`), with a pause of a quarter of a second after every request |
| News collection (EODHD: the newest items filed under every ticker held or watched) | `news` | EODHD API key, and the news switch in Settings | at 7:00, 13:00 and 19:00 |
| Wallet check (the owner's own Electrum server: the transactions of the wallet's addresses) | `wallet` | Wallet public key, and the server's address in `PLUTOS_ELECTRUM_SERVER` | every full hour |
| US rate (New York Fed: the Federal Reserve's target range for the federal funds rate, as stated with each day of its rate table) | `us-rate` | nothing | once a day from 16:30 (`PLUTOS_STATISTICS_TIME`) |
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
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect wallet
```

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect us-rate
```

The other four statistics collectors run the same way, with the command from the table.

Every line of the IBKR report is matched to a price by its ISIN and the exchange it is
held on. Where EODHD lists it under another code there, a short list names the
listing to use: `listing_overrides.yaml` in the app's data folder (`PLUTOS_DATA_DIR`,
`/data` in the containers), next to the keys. That file is the owner's and is not part
of this repository; without it the list is empty.
[config/listing_overrides.yaml](config/listing_overrides.yaml) is an example of the
layout with the one line of the sample data, and is never read by plutos. There is no
automatic fallback: a line without a price shows "no price" and a warning on the
System page.

Every price fetch also keeps the price it brought as a point of its day, for a week.
The range "1D" is drawn from these points: the close of the day before, then every
price fetched during the latest day that has any, for net worth, a position, a watched
listing and the tiles of the Market board. With the refresh set to once a day, or for
a value that has no quote, "1D" is the last close against the one before it.

The US policy rate is the Federal Reserve's target range (for example 3.75–4.00%),
not the rate banks actually paid each other; the plot draws both ends of the range.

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
(share price times shares outstanding). The price is the one of the company's main
listing in dollars, wherever the owner's own line is held: shares bought on Xetra in
euros get the same size as shares bought in New York. A company without a main listing
in dollars at EODHD, or without a share count at EDGAR, has no size ("Not available").

The "Balance sheet" block shows four rows, each as wide as the company reports it.
"Cash and investments" is the company's own total of cash and short-term investments
where it reports one, else its cash plus its short-term investments, else its cash.
"Debt" is all debt in one line where the company reports that, else its long-term debt
with the part due within a year, else without it. "Net cash" is the first less the
second, and "Current ratio" is current assets for one unit of what is due within a
year; a company that does not split its balance sheet that way (a broker, a bank) has
none.

A company's sector and country come from two codes SEC EDGAR names for it: its industry
code (SIC) and the state or country of its business address. The two tables in
[src/plutos/labels.py](src/plutos/labels.py) turn them into one of the eleven sectors of
the Market page and into a country. They hold for every company; a code a table does
not know says "Not available" and is named in the result of the filings run ("no label
for: industry code 9995"), so that it can be added to the table. Both show as labels on
the page of a position, the sector also in "Paid and worth now", and the Positions page
can be spread by sector and by country.

## Bitcoin

plutos reads the wallet, never anything that can spend from it. It takes the wallet's
public key, works out the addresses the wallet uses (the ones to receive on and the
ones for change, each up to twenty unused ones in a row) and asks one server for their
transactions: the owner's own Electrum server, whose address is the setting
`PLUTOS_ELECTRUM_SERVER` (`host:port`, a plain connection inside the home network).
There is no default and no public server is ever asked; without the setting the wallet
check never runs.

Settings takes the public key of a wallet with one signer in these forms, and says why
when it refuses another:

- a `zpub` (addresses that begin with `bc1q`) or a `ypub` (`3…`), as the wallet's app
  shows it;
- an `xpub` inside the brackets that say which kind of address it stands for:
  `wpkh(xpub…)` for `bc1q…`, `sh(wpkh(xpub…))` for `3…`, `tr(xpub…)` for `bc1p…` or
  `pkh(xpub…)` for `1…`. An `xpub` alone does not say, so it is refused, never guessed;
- several of these, separated by spaces, for a wallet that keeps each kind of address
  in an account of its own.

Private keys, keys of the test network, wallets with several signers and other paths
are refused. The key arithmetic and the reading of transactions are done by
[embit](https://github.com/diybitcoinhardware/embit).

What the wallet check stores is one row per transaction that is in a block: coins that
arrived from outside, or coins sent out (the wallet's own change is neither). Each row
gets what its coins were worth that day, from the day's Bitcoin price in euros, once
the day is over. From there Bitcoin is a position like the others:

- net worth and its history count the coins held on a day at that day's price;
- an arrival counts like a buy at the day's price, coins sent out like a sale at the
  day's price, first in first out, as for shares. Network fees are not tracked: a fee
  leaves the wallet with the coins it was paid for;
- on the page of the position, "Your buys" lists the arrivals still held with their
  cost marked "estimated". "Adjust" takes what an arrival really cost; it is stored,
  marked "typed in" and counts in "paid" and performance from then on. An empty field
  goes back to the day's price.

Removing the public key in Settings takes Bitcoin out of net worth; the stored rows and
the typed-in costs stay and count again when the key is back. plutos does not read a
Lightning balance and has no connection to an exchange.

The sample answers the wallet check is tested on are made up, for the published test
wallet of the address standards; they are to be replaced by answers recorded from a
real server for the same test wallet once the node runs.

## Watchlist

The card "Watchlist" on the Positions page takes a ticker or a name. "Look up" asks
EODHD's search once and lists what it found; a listing can be added when it is a share
or a fund, has an ISIN at EODHD and trades on an exchange plutos has prices for (the
United States, Xetra, Frankfurt, Paris, Amsterdam, Brussels, London, Zurich, Milan,
Madrid, Stockholm, Vienna). Every other listing is shown with the reason it cannot be
added. Needs the EODHD API key; each lookup and each add is a run on the System page
("Ticker lookup"). This is the one place where the web service asks a source itself.

A watched listing gets prices with the next price refresh (one is queued at once), a
row with its change over the chosen range, and a page of its own with the price in
euros, the price chart and its news. A watched company is treated like one held: it
has the "Key figures" card (without the row about your own dividends; the filings
check asks SEC EDGAR about it, so the card fills with the next check, the next
morning), the tile "Next earnings" and the cards "Latest earnings read", "Outlook" and
"Connected positions", once the dates job and the reads job are switched on and have
run. Its report date stands in "Coming up" on the Overview, marked "Watchlist", and it
has a row on the Reports page after the companies held. Only what needs a purchase
stays empty: it has no buys, no value, no gain, no dividends and no share of net
worth, and it never counts into net worth. "Remove" takes it off the list; what was fetched for it stays. Something
watched that is bought later shows as a position and no longer on the watchlist.

## Backups

The worker writes a backup of the database into the data directory every day at 03:00
(`PLUTOS_BACKUP_TIME`): `backups/plutos-YYYY-MM-DD.dump`. Every backup of the last 7
days and the Sunday backups of the last 35 days are kept.

That a backup can be played back is checked by doing it:

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos check-backup
```

The command writes today's backup, restores that file into an empty database next to
the real one (`plutos_restore_check`), compares the two table by table (the number of
rows and a fingerprint of every row), prints the result and removes the empty database
again. It ends with an error if a table is missing or differs, and it is on the System
page as "Backup check". The real database is only read.

## Claude jobs

Three jobs ask Claude. Each has a switch in Settings ("Pipeline and budget") and is
off after the first start. A job that is off is never started by the worker and, when
started by hand, stops with "This job is switched off in Settings." before it reads a
key; nothing is sent to Claude. Sample data runs none of them.

| Job | Command | Needs | When | What it stores |
|---|---|---|---|---|
| Dates lookup | `dates` | Claude API key | on Mondays from 06:20 (`PLUTOS_DATES_TIME`), and again once a company has published results | per company held or watched and per event of the economy calendar a firm date with the address it was found at, or "Not announced" |
| News linking | `news-links` | Claude API key; news fetched by the news collection | ten minutes after each news collection | per item: about which positions, about the whole market or about nothing; what happened and why it matters |
| Report reads | `reads` | Claude API key, SEC contact address; a results announcement at SEC EDGAR (the quarterly report is added once it is filed) | once a day from 06:00 (`PLUTOS_READS_TIME`), and every hour while requests wait at the Batch API | per company held or watched, the read of a quarter in the layout of the Reports page |

```bash
docker compose -f docker-compose.dev.yml exec worker python -m plutos collect dates
```

What holds for all three:

- The answer has a fixed layout, sent to the API as a JSON schema and checked again
  when it comes back. An answer Claude declined, one that was cut off and one that
  does not match the layout count as failed: nothing is stored, the page says "Not
  available" and the System page shows the failure.
- Code checks what a rule can check. A date must lie in the future and its address
  must be among the pages the search returned and on a site that counts: the
  organisation's own site and, for a company's release, Business Wire, PR Newswire
  and GlobeNewswire. No other host counts; a date read anywhere else is "Not
  announced". Every statement and number of a read carries the
  exact words it came from, and a read with words that are not in the document is
  rejected whole.
- The dates job uses the API's web search tool, restricted to exactly those sites
  (a company's own site is the one SEC EDGAR names for it; without one, the three
  release services are searched). The news job sends about 20 items a request. The reads job reads the latest
  quarter directly and the seven quarters before it once through the Batch API, which
  fills "Do they keep their word?".
- A read is written as soon as the results announcement is at SEC EDGAR, from the
  announcement alone, and written again once the quarterly report is filed (days or
  weeks later; the report holds more, for example the largest customers and the
  risks). Until then the Reports page says "Full report not filed yet". Which quarter
  an announcement is about is read from its text by a rule: the one date it names that
  lies a quarter after the last reported quarter's end. Where there is no single such
  date, the read waits for the report. If the second read fails a check, the first one
  stays.
- The card "Latest earnings read" of a position also shows "What changed since last
  quarter" and the revenue of the last eight quarters as bars. Both are computed from
  what is stored, without another call: revenue against the quarter before and a year
  ago, the operating margin against a year ago and free cash flow from SEC EDGAR's
  figures, and the range the company gave for the next quarter against the one it gave
  a quarter earlier, from the two reads. While the report is not filed, EDGAR has no
  figures for the newest quarter: revenue and operating income then come from the
  read of the announcement, and free cash flow says "Not available".
- A watched company is looked up and read like one held: one more search request in
  every dates run, and eight reads once (the latest directly, seven through the Batch
  API), then two a quarter, under the same switches and the same cap. A read names
  only positions held as connected, never something else that is watched.
- Model, tokens and dollars of every call are recorded with the run. The System page
  shows the cost per job and day ("What it costs") against the budget of $200 a
  month.
- The cap in Settings ("Stop the Claude jobs at, US dollars a month", $150 at the
  start) stops the three jobs once the month's cost has reached it. The budget itself
  is the spend limit set in the Claude Console; plutos cannot set it.

## Develop

Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 24 for the frontend.

```bash
uv sync
docker compose -f docker-compose.dev.yml up -d postgres   # database for the tests
export PLUTOS_TEST_DATABASE_URL=postgresql+asyncpg://plutos:plutos@localhost:5442/plutos_test
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pytest tests/e2e    # the real image in Docker, with a fake Claude API, fake statistics offices, a fake EODHD and a fake Electrum server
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
IBKR, EODHD, SEC EDGAR and the Electrum server are written by hand in the sources'
formats, with a made-up account, a published test wallet and made-up numbers; those of the statistics offices are their real public answers,
recorded once. The Claude jobs are tested with a fake client that returns
hand-written answers, and the Docker tests check that a fresh start and a start with
every switch off send nothing to the Claude API. The Docker tests also watch a
listing against a fake EODHD that answers from the same samples, read the test wallet
from a fake Electrum server, type in a cost and stop and start the containers, and run
the backup check on the database they filled.
Settings of the processes are listed in [.env.example](.env.example).

## Layout

| Path | What |
|---|---|
| `src/plutos/` | The Python package: worker, collectors, rules, API, database, Claude client, demo data |
| `config/` | An example of the listing override list (`listing_overrides.yaml`); the list plutos reads lies in the data folder |
| `web/` | The frontend (React, Vite, TypeScript) |
| `tests/` | `unit/` (with database), `scripts/` (compose files), `e2e/` (Docker) |
| `docker-compose.dev.yml` | This machine, built from the working copy |
| `docker-compose.prod.yml` | The released image, as the Umbrel app runs it |
| `design/mockup/` | The first design, not updated; the app is the reference |
| `docs/build-plan.md` | The plan |
| `checks/` | Scripts that checked the sources; on the development machine only, not in git |
