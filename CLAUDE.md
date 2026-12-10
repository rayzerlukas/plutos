# plutos – notes for Claude

plutos: a private finance site for one owner on their Umbrel home server (Python 3.13,
uv; React, Vite and TypeScript in `web/`). It shows net worth (Interactive Brokers and a
Bitcoin hardware wallet), a Market page, company figures and Claude-written reads of
quarterly reports. The owner is a product designer, not a programmer, and communicates
in German: explain results in plain words and by what can be seen and opened. Code,
comments, commit messages and docs are in English.

The documentation describes what is built: no plans, no history of decisions. The app
itself is the look: run it in demo mode to see a page.

## Rules that hold everywhere
- **Read only, pull only.** plutos never trades, alerts or gives buy or sell advice, and
  sends no notifications. The IBKR connection can only read; the wallet connection uses
  the public key only. Never add order placement.
- **"Not available" instead of workarounds.** Where a source does not deliver a figure,
  the page says "Not available". No per-company special cases, no calculated
  substitutes, no extra source to fill one gap.
- **By kind, never by name.** Every position is a company, a fund or Bitcoin. Code may
  branch on the kind, never on a ticker. A new tag or code goes into the one list or
  table for all companies (`edgar.FIGURES`, `plutos.labels`).
- **Rules first, Claude second.** Whatever a rule can compute is computed. Claude is
  used only where something has to be read or judged, with a fixed input and output
  layout, and what a rule can check is checked in code after the answer.
- **No flags, no explainer blocks** in the pages.
- **Tests never call a real source.** They run on recorded or made-up answers and need
  no network and no key. Never call a real source or node yourself either.
- **Public repository.** Nothing of the owner's is in it: no key, account number,
  address, real amount or holding. The owner's own configuration lives in the app's
  data folder. Samples, tests and examples are made up.

## Secrets
- Keys, tokens, the SEC contact address and the wallet's public key are typed into the
  Settings page and stored in `<data dir>/secrets.json` (`plutos.secrets`). Nowhere
  else: not in the repository, not in `.env`, not in the database, not in the olymp store.
- A saved secret never goes back to the browser in full (`is_set` and at most the last
  four characters), is never logged and never put into an error message, a run result
  or a URL. `tests/unit/test_plutos_api.py` holds this; keep it passing.
- IBKR Flex and EODHD accept their key only in the request address. So a collector
  never logs a request address and words its own errors instead of passing on the
  library's. The collector tests check that no key reaches a run result, an error or a
  log; keep that for every new source.
- The SEC contact address is treated like a key and sent to EDGAR only; tests use a
  made-up address. The wallet's public key and everything
  worked out from it (addresses, script hashes, transaction ids) are treated like a
  key: sent to the owner's own Electrum server only, never logged, never in an error, a
  run result or a URL. `tests/unit/test_plutos_wallet.py` holds this.
- Never read a file that holds real keys (for example a `.env` outside this
  repository), and never put a real key, token, account number or the owner's e-mail
  address into a file, a command or a request.

## Structure
How plutos works is in `docs/how-it-works.md`; this is the map.
- `src/plutos/`: one package, two processes from one image: `python -m plutos run`, the
  worker (`schedule`, `jobs`, `worker`), and `python -m plutos web`, the FastAPI JSON
  API under `/api` plus the built frontend (`web/api.py`).
- `db` (models, migrations; `runs` is the job queue and the record of every run),
  `collectors` (one module per source: parser, fetch, store), `rules` (every figure as a
  pure function), `labels` (sector and country tables).
- `portfolio`, `figures`, `market`, `briefing`, `reports`, `watchlist`, `system`: each
  builds its pages' answers from one object of plain values, filled by `load` from the
  database or by `demo` from the sample data, so both go through the same code.
- `claude`: the only way to call Claude (`ClaudeClient`, `pricing`, `budget`) and the
  jobs `dates`, `news`, `reads`. Each has a switch in Settings, off by default; keep the
  order switch, cap, key, request. Before changing this package, check the current SDK
  and prices in the official Anthropic documentation; do not write them from memory.
- `web/`: the frontend. `src/api/schema.d.ts` is generated, never edited by hand;
  `LineChart.tsx` is the one line chart, `NewsList.tsx` the one news list.
- `tests/unit/` (with `samples/`), `tests/scripts/`, `tests/e2e/` (the real image with a
  fake of every source). `checks/` and `parked/` belong to other work: leave them alone.

## Documentation
`README.md` plus `docs/setup.md`, `docs/reference.md`, `docs/how-it-works.md`,
`docs/development.md`. Update them in the same pull request when something a user or
developer needs to know changes (new settings also in `.env.example`). Keep them short:
edit and condense instead of appending, and describe what is, not how it came.

## Commands
```bash
uv sync
uv run pytest                 # needs the dev postgres (PLUTOS_TEST_DATABASE_URL)
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pytest tests/e2e       # needs Docker; for startup, compose, Dockerfile, worker + web
cd web && npm run lint && npm run typecheck && npm test
uv run python scripts/export_openapi.py && (cd web && npm run gen:api)   # after any API change
```
Run the checks before committing; details and the demo stack in `docs/development.md`.
Only the owner runs `python -m plutos collect …` against real sources. Test file names
must be unique across the repository (`test_plutos_*.py`).

## Conventions
- Dependencies: `uv add <dep>` / `npm install <dep>`; commit both lock files.
- Keep it simple: asyncio and APScheduler, Postgres (also as the job queue), no Redis,
  Celery or Kubernetes. Three services: `postgres`, `worker`, `web`.
- Every bug found in real use gets a regression test in the earliest layer that would
  have caught it. Every rule has a hand-calculated example; change both together.
- Times are shown in the app's time zone, money in euros, Claude cost in US dollars.

## Git workflow
- Never commit or push to `main`. Work on a branch and open a pull request; lint, types
  and tests are required on `main`.
- Commit messages and PR titles: Conventional Commits with the app as scope,
  e.g. `feat(plutos): add the runs table`.
- Versions live only in git tags `vX.Y.Z`; read them via
  `plutos.common.version.app_version()`.
