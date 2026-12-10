# plutos

plutos is a private finance site for one owner on their own home server. It shows what
the positions at Interactive Brokers and the coins in a Bitcoin wallet are worth, how
they move and what the companies report. It only reads: it never trades, alerts or
recommends.

- **Net worth and positions:** net worth with its history, performance without the
  money you added, a comparison with the S&P 500, and for every position its value,
  what you paid, your buys and how the positions move together.
- **Bitcoin:** the coins of a hardware wallet, read with its public key from your own
  Electrum server.
- **Market:** indices, EUR / USD, gold, silver, Brent, Bitcoin, the eleven sectors, and
  rates, inflation, unemployment and consumer mood from the statistics offices.
- **Companies:** key figures by quarter from SEC EDGAR, and reads of results
  announcements and quarterly reports written by Claude, every statement with the words
  it came from.
- **Watchlist:** listings you watch without owning them, with prices, news and reads.
- **System and Settings:** every source and every run with its result and cost; keys,
  switches and the cost cap.

## Install

plutos runs as an [Umbrel](https://umbrel.com) app from the community app store
[rayzerlukas/olymp](https://github.com/rayzerlukas/olymp):

1. In umbrelOS, open **App Store → ⋯ → Community App Stores** and add
   `https://github.com/rayzerlukas/olymp`.
2. Open the store and install **plutos**. The Bitcoin node and Electrs are installed
   with it, as plutos depends on them.
3. Continue with [docs/setup.md](docs/setup.md).

## Run it with Docker

Anywhere else, plutos runs with Docker: three services, `postgres`, `worker` and `web`.
The site has no login of its own and is published on the machine it runs on only.

```bash
docker compose -f docker-compose.dev.yml up -d --build
```

builds the image from the working copy; open <http://localhost:8090>. With sample data
and no keys (nothing can be changed in this mode):

```bash
PLUTOS_DEMO=true docker compose -f docker-compose.dev.yml up -d --build
```

`docker-compose.prod.yml` runs a published image (`ghcr.io/rayzerlukas/plutos`) instead
of building one; `PLUTOS_VERSION` names the image tag and `PLUTOS_DATA_ROOT` the folder
for the database, the keys and the backups. Continue with [docs/setup.md](docs/setup.md).

## Documentation

| Document | Contents |
|---|---|
| [setup.md](docs/setup.md) | First start, keys and switches in Settings, the wallet, updates, backups, troubleshooting |
| [reference.md](docs/reference.md) | Settings, sources, command line, HTTP endpoints |
| [how-it-works.md](docs/how-it-works.md) | Processes, collectors, how every figure is defined, the Claude jobs, security |
| [development.md](docs/development.md) | Local setup, tests, checks, CI, git workflow |
