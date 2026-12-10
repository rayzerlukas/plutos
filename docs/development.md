# Development

## Setup

Requires [uv](https://docs.astral.sh/uv/) (Python 3.13) and Docker; Node 24 for the
frontend, or Docker in its place.

```bash
uv sync                                                   # plutos and dev tools into .venv
uv run pre-commit install                                 # git hooks, once per clone
docker compose -f docker-compose.dev.yml up -d postgres   # Postgres on 127.0.0.1:5442 (+ plutos_test)
export PLUTOS_TEST_DATABASE_URL=postgresql+asyncpg://plutos:plutos@localhost:5442/plutos_test
```

## Running locally

As containers, built from the working copy (<http://localhost:8090>):

```bash
docker compose -f docker-compose.dev.yml up -d --build
PLUTOS_DEMO=true docker compose -f docker-compose.dev.yml up -d   # the same, sample data
```

Demo mode needs no key and is the way to look at a page while working on it. Keys and
the database of the dev stack live in Docker volumes; `down -v` deletes them.

The frontend with hot reload, against the API on port 8090:

```bash
cd web && npm ci && npm run dev
```

Without Docker, copy `.env.example` to `.env` and run `uv run python -m plutos run` and
`uv run python -m plutos web` in two terminals. `.env` holds settings only, never a key.

## Tests

| Layer | Where | For |
|---|---|---|
| Unit and database | `tests/unit/` | Rules, collectors, jobs and the API, with Postgres |
| Scripts | `tests/scripts/` | The compose files and `scripts/export_openapi.py` |
| End-to-end | `tests/e2e/` | Startup, Compose, the Dockerfile, worker and web process together |
| Frontend | `web/src/**/*.test.ts(x)` | Pages and components against made-up API answers (vitest) |

```bash
uv run pytest                            # unit, database and script tests
uv run pytest tests/e2e                  # builds the image, starts the stack (needs Docker)
E2E_NO_BUILD=1 uv run pytest tests/e2e   # use the existing image plutos:dev
E2E_KEEP=1 uv run pytest tests/e2e       # keep the stack (http://127.0.0.1:18090)
```

Tests never call a real source and need no key and no network:

- **Sample answers** (`tests/unit/samples/`, its README says where each is from): those
  of IBKR, EODHD and SEC EDGAR are written by hand in the sources' formats with a
  made-up account and made-up figures; the Electrum server's are made up for the
  published test wallet of BIP 84; the statistics offices' are their public answers,
  recorded once.
- **Rules** have a hand-calculated example each (`tests/unit/test_plutos_rules.py`);
  change rule and example together.
- **Claude jobs** run on a fake client with hand-written answers.
- **Secrecy:** the collector tests check that no key, address or script hash reaches a
  run result, an error or a log. Keep that for every new source.
- **The e2e stack** is `docker-compose.dev.yml` plus `tests/e2e/docker-compose.e2e.yml`
  (project `plutos-e2e`): the real image with a fake Anthropic API, fake statistics
  offices, a fake EODHD and a fake Electrum server. Set no key there for a source
  without a fake. It also checks that a fresh start and a start with every switch off
  send nothing to the Claude API.

Database tests wipe the database named by `PLUTOS_TEST_DATABASE_URL`; without it they
are skipped and listed at the end of the run. Test file names must be unique across the
repository (`test_plutos_*.py`, `test_scripts_*.py`, `test_e2e_*.py`). Every bug found in
real use gets a regression test in the earliest layer that would have caught it.

### Database migrations

After changing `src/plutos/db/models.py`:

```bash
uv run alembic revision --autogenerate -m "describe the change"
```

Review the generated file. `test_migrations_match_models` fails if models and migrations
disagree.

### API types

The frontend's types (`web/src/api/schema.d.ts`) are generated from the backend and
never edited by hand. After any change to the API:

```bash
uv run python scripts/export_openapi.py && (cd web && npm run gen:api)
```

## Checks

Run before every commit:

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
cd web && npm run lint && npm run typecheck && npm test
```

Without Node on the machine, the frontend checks through Docker:

```bash
docker run --rm -v "$PWD/web":/web -w /web node:24-alpine sh -c "npm ci && npm run lint && npm run typecheck && npm test"
```

The pre-commit hooks run ruff, pyright, `uv lock` and gitleaks, and block commits on
`main`, private keys and files over 1 MB. Run the end-to-end tests for changes to
startup, configuration, Compose, the Dockerfile or the interplay of worker and web.

## CI

| Workflow | Runs |
|---|---|
| `ci.yml`: `backend` | ruff, pyright, pytest with Postgres, coverage of changed lines ≥ 90 % |
| `ci.yml`: `frontend` | lint, types, tests, build |
| `ci.yml`: `api-types` | fails if the generated API types are stale |
| `plutos-image.yml` | Builds the image; on `main` pushes `:main` and `:sha-<commit>` |
| `release.yml` | Manual release (below) |

Dependabot opens weekly updates for Actions, Python packages, npm packages and Docker
images.

## Git workflow

- Never commit to `main`. Work on a branch and open a pull request; `backend`,
  `frontend` and `api-types` must be green.
- Commit messages and PR titles follow
  [Conventional Commits](https://www.conventionalcommits.org/) with the app as scope,
  e.g. `feat(plutos): add the runs table`.
- Versions live only in git tags `vX.Y.Z`, see [Releases](#releases).
- The repository is public: no key, account number, address or real amount goes into a
  file, a test or a commit.

## Releases

Versions live only in git tags `vX.Y.Z`; `pyproject.toml` stays at `0.0.0`. The image gets
the version as `APP_VERSION` (`plutos.common.version.app_version()`, `dev` locally).

Release: **Actions → Release → Run workflow** on the default branch, choose `patch`,
`minor` or `major`. The next version comes from the newest `v*` tag; with no tag yet,
the first release is `0.1.0` whatever is chosen. The workflow

1. creates the tag and a GitHub Release with generated notes,
2. builds and pushes `ghcr.io/rayzerlukas/plutos` with `X.Y.Z`, `X.Y`, `latest` and
   `sha-<commit>`,
3. opens a pull request in [rayzerlukas/olymp](https://github.com/rayzerlukas/olymp)
   that sets `olymp-plutos`' version and image references (`X.Y.Z@sha256:…`) with
   `scripts/update_store.py`. This needs the secret `OLYMP_STORE_TOKEN`, a fine-grained
   token with Contents and Pull requests write access to `rayzerlukas/olymp` only;
   without it, the run summary shows the change to make by hand. The script stops with a
   message if `olymp-plutos` is not in the store yet.
