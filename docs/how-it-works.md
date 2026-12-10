# How it works

## Processes

One image (`ghcr.io/rayzerlukas/plutos`) runs two processes, next to Postgres:

| Service | Command | Does |
|---|---|---|
| worker | `python -m plutos run` | Migrates the database, looks once a minute which collector or job is due, runs queued jobs, writes the daily backup |
| web | `python -m plutos web` | JSON API under `/api` and the built frontend (React), on one port |
| postgres | – | Database (Postgres 17), also the job queue |

```
IBKR Flex   EODHD   SEC EDGAR   Electrum server   statistics offices
    └─────────┴─────────┼──────────────┴───────────────┘
                        ▼
          collectors (worker): one per source, read only
                        ▼
              Postgres: everything fetched is kept
              ┌─────────┴──────────┐
        rules: values,        Claude jobs: dates,
        performance, figures  news links, reads
              └─────────┬──────────┘
                        ▼
                 JSON API (web) ──▶ frontend in the browser
```

The web process only reads the database. The one exception is the watchlist: looking a
ticker up and adding a listing ask EODHD directly, each recorded as a run. A listing
can be watched when it is a share or a fund, has an ISIN and trades on an exchange
plutos has prices for. It gets prices and news like a position, and a watched company
the filings check, the key figures, the next report date and the reads. Only what needs
a purchase stays empty, and nothing watched ever counts into net worth.

## Collectors and runs

A collector has a parser for its source's format, a fetch and a store. The worker starts
one when its keys are set, no run of it is waiting or running, and it has not started
since the last moment it was due ([reference.md](reference.md#sources)). So a collector
also runs soon after its key is typed in, and a failed run waits for the next moment.

Every run is a row in `runs`: time, result in one line, requests, and for Claude the
model, tokens and dollars. The System page reads only this table. A job never takes the
worker down; a failure is worded by plutos itself and never repeats a library's text,
which could hold a key.

- **IBKR Flex.** Only shares and funds are read. The account number is never stored.
- **Prices.** Each line of the IBKR report is priced by its ISIN and the exchange it is
  held on. Where EODHD has no such listing, the owner's listing overrides name one; a
  line with neither shows "no price". There is no automatic fallback and no currency
  conversion. Every fetch also keeps its price as a point of the day, for a week. At the
  weekend only what trades then (Bitcoin) is fetched after the day's first run. Gold and
  silver have one value a day, and Brent's feed runs some trading days behind; every
  tile of the Market board shows the day or time its value is from.
- **SEC EDGAR.** For every company held or watched: tagged figures with their history,
  results announcements, reports, insider filings. Sector and country come from EDGAR's
  industry code and the code of the business address, through the two tables in
  `plutos.labels`; an unknown code is "Not available" and named in the run.
- **Wallet.** The addresses are worked out from the public key (receive and change, up
  to 20 unused in a row) and asked at the owner's Electrum server over a plain TCP
  line. One row is stored per confirmed transaction that brought coins in or sent coins
  out; the wallet's own change is neither. Rows are never deleted.
- **Statistics offices.** Five public sources without a key.

## Figures

These hold on every page. All money is in euros. The rules are pure functions in
`plutos.rules`, each with a hand-calculated example in the tests.

- **Position:** everything held under one ISIN; lines on two exchanges are one position.
  Each is a company, a fund or Bitcoin.
- **Value:** shares times the price of the listing the line is held on. A company's
  chart, news and figures use its main (US) listing, whichever line is held.
- **Net worth:** the value of all open positions plus Bitcoin. Cash at the broker is not
  part of it.
- **Net worth history:** for shares, IBKR's own daily stock value from the first day of
  the account; for Bitcoin, the coins held at the end of a day times that day's price.
  Today's value comes from the latest prices.
- **Added by you:** the euros spent on buys minus the euros received from sells in the
  range, plus the cost of Bitcoin that arrived.
- **Performance:** the return over the range with "added by you" taken out, computed day
  by day and chained. A day's return is (value at the end + euros from sells +
  dividends) / (value the day before + euros spent on buys) − 1. A buy counts from the
  start of its day, a sell to the end of its day; dividends count as gain, after
  withholding tax. Sold positions count for the days they were held.
- **Paid:** what the shares still held cost, first bought first sold, each buy at the
  exchange rate of its day and with its fees.
- **Versus market:** the same range for a fund on the S&P 500 (SPY) in euros with
  dividends reinvested. It is the only yardstick and not a setting.
- **What moved net worth:** per position, its change in value in the range with the
  money put in or taken out left aside.
- **What moves together:** the correlation of the daily price changes of two positions
  over the last year, on the days both have a price.
- **Spread:** by kind, currency, sector, country and company size (market value in
  dollars from the main listing: above $1tn, $200bn to $1tn, below). "Spread like n
  equal positions" is 1 / the sum of the squared shares.
- **Range "1D":** the close of the day before, then every price fetched during the
  latest day that has any. Without such points it is the last close against the one
  before.
- **The cost of a Bitcoin arrival:** the coins times the Bitcoin price of that day in
  euros, taken once the day is over, until the owner types in what was paid. Coins sent
  out count like a sale at that day's price and take the oldest coins first. Network
  fees are not tracked: a fee leaves the wallet with the coins it was paid for.

### Key figures

Company figures come from the tags a company puts on the numbers of its reports.
`edgar.FIGURES` is the one list of accepted tags per figure, the same for all
companies: the first listed tag the company uses gives the figure, unless its newest
period is older than the company's latest report. A figure under none of the tags is
"Not available", never estimated; so is the whole card for a fund or a company that
files no tagged quarterly figures.

Figures are shown for single quarters in the company's reporting currency. Where a
company reports a sum since the start of its year (cash flows always, and the fourth
quarter of everything), the quarter is that sum less the sum up to the quarter before.
A figure that is no sum (earnings per share) is only taken where the quarter itself was
reported. The card has six blocks (growth, margins, cash, balance sheet, valuation,
shares and payouts), each row with the latest quarter, the change on a year before or
the 5-year average, and a line over as many quarters as exist.

## Claude jobs

Three jobs call the Claude API, through `plutos.claude.ClaudeClient` only. Whatever a
rule can compute is computed; Claude reads and judges, with a fixed input and output.

| Job | Model | Reads | Stores |
|---|---|---|---|
| Dates | `claude-haiku-5-5` | A web search restricted to the organisation's own site and, for a company, Business Wire, PR Newswire and GlobeNewswire | Per company held or watched and per event of the economy calendar: a date with the address it stands on, or "Not announced" |
| News | `claude-haiku-5-5` | The news items EODHD delivered, about 20 a request, no tools | Per item: which positions it is really about, or the whole market, or nothing; what happened and why it matters |
| Reads | `claude-sonnet-5-5` | A company's results announcement and quarterly report from SEC EDGAR, no tools | One read per company and quarter in the layout of the Reports page |

- **Order before every request:** the job's switch in Settings, the monthly cap, the
  key, then the request. A job that is off is never due and, started by hand, stops
  before a key is read.
- **Fixed layout:** every answer has a layout sent as a JSON schema and checked again
  when it comes back. A declined, cut-off or non-matching answer fails the job and
  stores nothing; the page says "Not available".
- **Checks in code:** a date must lie in the future and its address must be on one of
  the sites searched and among the pages the search returned, else it is "Not
  announced". Every statement and number of a read carries the exact words it came
  from; a read with a quote that is not in the document is rejected whole. An item a
  company does not report is the value "not reported", not an empty field.
- **Reads:** written from the results announcement as soon as it is at EDGAR, and again
  when the quarterly report follows; a second read that fails a check leaves the first.
  The latest quarter is read directly, the seven before it once through the Batch API.
  "What changed since last quarter" and the revenue bars are computed from the stored
  figures and reads, without another call. A read names only positions held as connected.
- **When:** dates on Mondays and again after a company published results; news links
  ten minutes after each news collection, shown for 14 days; reads once a day after the
  filings check.
- **Cost:** every call's model, tokens and dollars are recorded with its run, priced
  from `plutos.claude.pricing`; a model without a price is refused before it is called.
  The System page shows cost per job and day against the budget of $200 a month.

## Demo mode

`PLUTOS_DEMO=true` serves fixed sample data behind the same API: `plutos.demo` fills the
same plain-value objects the database fills, so both go through the same code. It runs
no collector and no Claude job, and nothing can be changed. It is for development, tests
and screenshots; `docker-compose.prod.yml` has no switch for it.

## Data model

| Tables | Contents |
|---|---|
| `instruments`, `listings`, `positions`, `trades`, `dividends`, `net_worth_days` | one row per ISIN with kind and labels; what IBKR reports, with the daily stock value |
| `prices`, `quotes`, `price_moments`, `exchange_rates` | daily closes, latest quotes, the points of a day, rates |
| `bitcoin_moves` | coins that arrived or were sent out, their worth that day, the typed-in cost |
| `company_figures`, `filings`, `filing_texts`, `statistics` | tagged figures, filings and their text; the statistics series |
| `news`, `news_links`, `dates`, `reads`, `claude_batches` | what the Claude jobs work on and store |
| `watchlist`, `settings`, `runs` | what is watched; refresh, switches, cap; every run and the job queue |

Migrations (Alembic) run when the worker starts. Keys are never stored in the database.

## Security

- **Read only.** plutos never trades. The IBKR connection is a report query; the wallet
  connection uses the public key only, and a private key is refused.
- **Pull only.** No notifications, no alerts, no buy or sell advice.
- **No login of its own.** The web service listens on `127.0.0.1` of its host and must
  stay behind a login or inside a private network.
- **Keys** are typed into Settings and live only in `<data dir>/secrets.json` (mode
  600). A saved key never goes back to the browser in full and is never logged or put
  into an error, a run result or a URL. IBKR Flex and EODHD accept their key only in the
  request address, so no request address is ever logged.
- **The wallet's public key and everything worked out from it** (addresses, script
  hashes) go to the owner's own Electrum server only and are kept like a key. The run
  result counts transactions and names no amount, address or transaction id.
- **The SEC contact address** is sent to EDGAR only.
- **Public repository.** Nothing of the owner's is in it: no key, account number,
  address, real amount or holding. Sample data and tests are made up.
