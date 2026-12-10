# Setup

plutos runs as three Docker services from one image: as an Umbrel app
(see the [README](../README.md#install)) or with Docker on any Linux machine (see the
[README](../README.md#run-it-with-docker)). It starts without any settings. Until a key
is typed in, the pages say "Not available", except for the statistics on the Market
page, which need no key.

## On an Umbrel

Install plutos from the community app store as described in the README. What differs
from the Docker setup below:

- **Dependencies.** The Bitcoin node and Electrs are installed first, as dependencies of
  the app. Umbrel hands Electrs' address to plutos, so `PLUTOS_ELECTRUM_SERVER` is not
  set by hand; only the wallet's public key is typed into Settings (see
  [The Bitcoin wallet](#the-bitcoin-wallet)).
- **Login.** Open plutos from its icon in umbrelOS. The site is behind the Umbrel login,
  which is the login the site itself lacks.
- **Data.** In the app's data folder on the Umbrel, `~/umbrel/app-data/olymp-plutos/data/`:
  `app/` holds `secrets.json`, `backups/` and `listing_overrides.yaml`, `postgres/` the
  database (see [Backups and restore](#backups-and-restore)).
- **Updates** come through the app store: update plutos in umbrelOS.

Everything from [Connections and keys](#connections-and-keys) on holds on the Umbrel
too. The `docker compose` commands in this document are for the Docker setup.

## First start with Docker

The commands below use `docker-compose.prod.yml`; with a stack built from the working
copy, use `docker-compose.dev.yml` instead.

```bash
PLUTOS_VERSION=main docker compose -f docker-compose.prod.yml up -d
```

Open <http://localhost:8090>. The site has no login of its own: it is published on
`127.0.0.1` only and must stay behind a login or inside a private network.

Everything of yours is typed into the page **Settings** or lies in the data folder
(`PLUTOS_DATA_ROOT`, default `./data`). Nothing of it belongs in a compose file, a `.env`
file or this repository.

## Connections and keys

Choose the key under "Key for", paste it and save. A saved key is never shown again:
the page says that it is set and, for long keys, its last four characters.

| Source | Key | What it is |
|---|---|---|
| EODHD | API key | The key of your EODHD plan: prices, exchange rates, the Market board, news |
| IBKR Flex query | Flex token, Flex query id | From IBKR's Flex Web Service. The query must deliver, as XML: security information, net asset value in the base currency (euros), open positions, trades, cash transactions and conversion rates |
| SEC EDGAR | Contact address | An e-mail address. EDGAR takes no key but refuses requests that do not name a contact; plutos sends it to EDGAR only |
| Bitcoin node | Wallet public key | The public key of your wallet, see below |
| Claude API | API key | A key of the Claude Console, best from a workspace of its own with a monthly spend limit |

The worker starts fetching from a source by itself once its keys are set, within a
minute. The page **System** shows every source and every run with its result.

## The Bitcoin wallet

plutos reads the wallet with its public key from your own Electrum server. It needs two
things:

1. **The server's address**, as the environment variable `PLUTOS_ELECTRUM_SERVER` of the
   worker (`host:port` or `tcp://host:port`, the server's plain TCP port inside your
   network). There is no default and no public server is ever asked; without the
   variable the wallet is never read. The Bitcoin node behind the server must be fully
   synced and the server fully indexed. On an Umbrel, Electrs hands in the address and
   the variable is not set by hand.
2. **The wallet's public key** in Settings, for a wallet with one signer:
   - a `zpub` (addresses beginning with `bc1q`) or a `ypub` (`3…`), as the wallet's app
     shows it;
   - an `xpub` inside the brackets that name the kind of address: `wpkh(xpub…)` for
     `bc1q…`, `sh(wpkh(xpub…))` for `3…`, `tr(xpub…)` for `bc1p…`, `pkh(xpub…)` for `1…`.
     An `xpub` alone does not say which kind and is refused;
   - several of these separated by spaces, for a wallet that keeps each kind of address
     in an account of its own.

Private keys, keys of the test network, wallets with several signers and other
derivation paths are refused, with the reason. The wallet is read every full hour.

On the page of the position Bitcoin, "Your buys" lists the coins that arrived. Each
cost is the Bitcoin price of that day ("estimated") until you click "Adjust" and type
in what you paid ("typed in"). An empty field goes back to the day's price.

## Price refresh, Claude jobs and the cost cap

- **Price refresh** sets how often prices are fetched: every 15 minutes, every 60
  minutes or once a day.
- **Pipeline and budget** has one switch per Claude job: "Look up dates", "Collect and
  link news" and "Write a read after each report". All are off after the first start,
  and a job that is off sends nothing to Claude.
- **Stop the Claude jobs at, US dollars a month** is the cap, $150 at the start and at
  most $200. Once the month's cost has reached it, the jobs stop until the next month.
  The cap is plutos's own; the spend limit of your Claude workspace is set in the Claude
  Console.

## Listing overrides

Every line of the IBKR report is priced by its ISIN and the exchange it is held on.
Where EODHD lists it under another code there, the line shows "no price" and the
System page a warning. Name the listing to use in `app/listing_overrides.yaml` in the
data folder:

```yaml
US22788C1053:      # ISIN
  IBIS: 45C.F      # IBKR's code of the exchange: the EODHD listing to price it from
```

The listing must be one EODHD lists for the same ISIN, in the line's own currency.
[config/listing_overrides.yaml](../config/listing_overrides.yaml) shows the layout and
is never read.

## Updates

With Docker, `PLUTOS_VERSION` is a released version such as `0.1.0`, `0.1` for the latest
patch of it, `latest`, or `main` for the last state of the main branch:

```bash
PLUTOS_VERSION=<tag> docker compose -f docker-compose.prod.yml up -d
```

The worker applies database migrations when it starts; the web service waits for it.

## Backups and restore

The worker writes a backup of the database every day at 03:00 (`PLUTOS_BACKUP_TIME`).
All data lives under `PLUTOS_DATA_ROOT` (on an Umbrel, `~/umbrel/app-data/olymp-plutos/data/`):

| Folder | Content |
|---|---|
| `postgres/` | database |
| `app/secrets.json` | the keys typed into Settings |
| `app/listing_overrides.yaml` | your listing overrides, if any |
| `app/backups/` | `plutos-YYYY-MM-DD.dump`; kept: the last 7 days, Sunday backups for 35 days |

Copy `app/` off the machine regularly. Check that a backup can be played back:

```bash
docker compose -f docker-compose.prod.yml exec worker python -m plutos check-backup
```

It writes today's backup, restores it into an empty database next to the real one,
compares every table and removes the copy again. The real database is only read.

Restore a backup:

```bash
docker compose -f docker-compose.prod.yml stop worker web
docker compose -f docker-compose.prod.yml run --rm worker pg_restore --clean --if-exists \
  --no-owner --dbname=postgresql://plutos:plutos@postgres:5432/plutos \
  /data/backups/plutos-YYYY-MM-DD.dump
docker compose -f docker-compose.prod.yml start worker web
```

## Troubleshooting

Logs: `docker compose -f docker-compose.prod.yml logs worker` (and `web`). The page
**System** shows the result of every run; a run can be started by hand, see
[reference.md](reference.md#command-line).

| Symptom | Fix |
|---|---|
| A page says "Not available" | The source has no key yet, has not run yet or did not deliver the figure: see its runs on **System** |
| `The key for this source is not set in Settings.` | Type the key into **Settings** |
| `The SEC contact is not set in Settings.` | Type the contact address into **Settings** |
| `This job is switched off in Settings.` | Switch the Claude job on under "Pipeline and budget" |
| `The monthly cap for Claude … is reached` | Raise the cap in **Settings**, or wait for the next month |
| A position shows "no price"; the price refresh says `no price for …` | Add the line to the listing overrides |
| `The address of the Electrum server is not set (PLUTOS_ELECTRUM_SERVER).` | Set the variable for the worker and start it again; on an Umbrel, check that Electrs is installed and running |
| `The Electrum server could not be reached.` | Check host and port, and that the worker's container can reach the server |
| `The Electrum server does not know a block of the wallet yet.` | The node or the server is still catching up; the next check reads the rest |
| `An xpub alone does not say which kind of address the wallet uses.` | Type it inside `wpkh(…)`, `sh(wpkh(…))`, `tr(…)` or `pkh(…)` |
| Bitcoin shows fewer coins than the wallet | The wallet uses a second kind of address: add its public key, separated by a space |
| The filings run says `no label for: industry code …` | The code is missing in the tables of `src/plutos/labels.py`; sector or country says "Not available" until it is added |
| A company's "Key figures" say "Not available" | A fund, or a company that files no tagged quarterly figures at SEC EDGAR |
| Nothing can be changed, "Sample data" in the header | The stack runs in demo mode (`PLUTOS_DEMO=true`) |
