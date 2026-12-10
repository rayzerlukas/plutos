# Reference

## Settings

Settings of the processes are environment variables with the prefix `PLUTOS_`. They are
read from, in increasing priority: `.env` in the working directory, the file named by
`PLUTOS_ENV_FILE`, and real environment variables. Empty values (`KEY=`) count as not
set. No key or token is a setting: those are typed into the Settings page (below).

| Variable | Default | Meaning |
|---|---|---|
| `PLUTOS_DATABASE_URL` | `postgresql+asyncpg://plutos:plutos@localhost:5442/plutos` | Postgres connection (driver `asyncpg`) |
| `PLUTOS_DATA_DIR` | `/data` | Data folder: `secrets.json`, `listing_overrides.yaml`, `backups/` |
| `PLUTOS_DEMO` | `false` | Serve the fixed sample data; nothing is fetched and nothing can be changed. For development and tests |
| `PLUTOS_TIMEZONE` | `Europe/Berlin` | Time zone of the schedules and of the times shown |
| `PLUTOS_ELECTRUM_SERVER` | – | Your own Electrum server for the wallet check, `host:port` or `tcp://host:port`. Not set: the wallet is never read |
| `PLUTOS_BACKUP_TIME` | `03:00` | Daily database backup |
| `PLUTOS_FLEX_TIME` | `05:30` | From when the day's IBKR Flex report is fetched |
| `PLUTOS_EDGAR_TIME` | `05:40` | From when SEC EDGAR is asked, once a day |
| `PLUTOS_READS_TIME` | `06:00` | From when the reads job looks for reports, once a day |
| `PLUTOS_DATES_TIME` | `06:20` | From when the dates job runs, on Mondays |
| `PLUTOS_STATISTICS_TIME` | `16:30` | From when the statistics offices are asked, once a day |
| `PLUTOS_WEB_HOST` | `127.0.0.1` | Listen address of the web process |
| `PLUTOS_WEB_PORT` | `8090` | Listen port of the web process |
| `PLUTOS_WEB_DIR` | `/opt/plutos/web` | The built frontend; if missing, only the API is served |
| `PLUTOS_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `PLUTOS_LOG_JSON` | `true` | JSON logs; `false` for readable console output |
| `PLUTOS_ANTHROPIC_BASE_URL`, `PLUTOS_EODHD_BASE_URL`, `PLUTOS_EDGAR_BASE_URL`, `PLUTOS_STATISTICS_BASE_URL` | – | Tests only: a server that stands in for the source |
| `PLUTOS_TEST_DATABASE_URL` | – | Tests only: the database the test suite wipes |

The compose files read four more: `PLUTOS_VERSION` (image tag, `docker-compose.prod.yml`
only), `PLUTOS_DATA_ROOT` (data folder on the host, default `./data`, prod only),
`PLUTOS_WEB_PUBLISH_PORT` (host port of the site, default `8090`, always bound to
`127.0.0.1`) and `PLUTOS_DB_PUBLISH_PORT` (host port of Postgres, dev only).

### The Settings page

| Setting | Stored in | Values |
|---|---|---|
| Keys: EODHD API key, IBKR Flex token and Flex query id, SEC contact address, wallet public key, Claude API key | `<data dir>/secrets.json` (mode 600) | Never sent back in full: set or not, and the last four characters of a long key |
| Price refresh | database | every 15 minutes (default), every 60 minutes, once a day |
| Claude jobs: dates, news, reads | database | one switch each, off by default |
| Cap for Claude, US dollars a month | database | 0 to 200, default 150 |

A change applies without a restart: the worker reads keys and settings before each run.

## Sources

| Source | Delivers | Needs | Asked |
|---|---|---|---|
| IBKR Flex query | Positions with cost, trades, dividends, the daily stock value in euros, exchange rates | Flex token, Flex query id | once a day from `PLUTOS_FLEX_TIME` |
| EODHD | Daily closes and quotes (15 to 20 minutes behind) for what is held or watched, exchange rates, the Market board, the sector funds, the Bitcoin price; news by ticker; the search by ticker or name | API key | prices by the refresh setting between 8:00 and 22:15 (once a day: 22:30); news at 7:00, 13:00 and 19:00 |
| SEC EDGAR | A company's tagged figures, results announcements, quarterly and annual reports, insider filings, its industry code and address | Contact address | once a day from `PLUTOS_EDGAR_TIME` |
| Your Electrum server | The transactions of the wallet's addresses | Wallet public key, `PLUTOS_ELECTRUM_SERVER` | every full hour |
| New York Fed | The Federal Reserve's target range | – | once a day from `PLUTOS_STATISTICS_TIME` |
| US labour statistics office | Consumer price index, unemployment rate | – | the same |
| University of Michigan | Consumer mood, final monthly values | – | the same |
| ECB | Deposit facility rate | – | the same |
| Eurostat | Euro area inflation | – | the same |
| Claude API | Dates, news links, reads (see [how-it-works.md](how-it-works.md#claude-jobs)) | API key, the job's switch | per job |

## Command line

The entry point is `python -m plutos <command>`: inside the worker container
(`docker compose -f docker-compose.prod.yml exec worker python -m plutos …`) or locally
with `uv run python -m plutos …`.

| Command | Does |
|---|---|
| `run` | Default: the worker. Migrate, then run scheduled and queued jobs |
| `web` | Serve the JSON API and the frontend |
| `migrate` | Apply database migrations |
| `backup` | Write one database backup into the data folder |
| `check-backup` | Write today's backup, restore it into an empty database, compare the two |
| `collect NAME` | Run one collector or job once, with the keys from Settings. The result is printed and recorded as a run |
| `health worker` | Exit 0 if the worker showed a sign of life within two minutes |

`collect` takes: `ibkr-flex`, `prices`, `filings`, `news`, `wallet`, `us-rate`,
`us-prices-and-unemployment`, `consumer-mood`, `euro-rate`, `euro-inflation`, and the
Claude jobs `dates`, `news-links`, `reads` (each stops at once while its switch is off).
In demo mode `collect` fetches nothing.

## HTTP endpoints

The web process serves the JSON API under `/api` and the frontend on every other path, on
one port, without authentication. Ranges are `1D`, `1W`, `1M`, `3M`, `6M`, `1Y`, `5Y`,
`All` (`?range=`). In demo mode every change answers `409`.

| Path | Does |
|---|---|
| `GET /api/health` | `{"status": "ok"}` |
| `GET /api/meta` | Version, demo mode, time zone, the time now |
| `GET /api/net-worth` | Net worth, its history, performance, versus market |
| `GET /api/positions`, `GET /api/positions/{isin}` | All positions with the splits; one position with price, buys and lines |
| `GET /api/positions/{isin}/figures`, `…/brief` | Key figures; news, next report date and the latest read |
| `PUT /api/bitcoin/arrivals/{id}` | The cost of an arrival in euros; `null` takes it back |
| `GET /api/market`, `/api/market/calendar`, `/api/market/news` | The Market page |
| `GET /api/coming-up`, `GET /api/news` | Dates ahead and news on the Overview |
| `GET /api/watchlist`, `GET /api/watchlist/{isin}`, `…/figures`, `…/brief` | The watchlist and one watched listing |
| `GET /api/watchlist/lookup`, `POST /api/watchlist`, `DELETE /api/watchlist/{isin}` | Look a ticker or name up at EODHD, add, remove |
| `GET /api/reports`, `GET /api/reports/{isin}` | The Reports page; the reads of one company |
| `GET /api/system` | Sources, runs and Claude cost of the last 14 days |
| `POST /api/jobs/claude-connection-test` | Queue one minimal Claude request for the worker |
| `GET /api/secrets`, `PUT`/`DELETE /api/secrets/{name}` | Which keys are set; save or remove one |
| `GET`/`PUT /api/settings` | Price refresh, job switches, cap |

Pages of the frontend: `/` (Overview), `/positions`, `/positions/{isin}`,
`/watchlist/{isin}`, `/reports`, `/reports/{isin}`, `/market`, `/system`, `/settings`.
