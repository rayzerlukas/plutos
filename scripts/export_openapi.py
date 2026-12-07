"""Write the API's OpenAPI schema to `web/openapi.json`.

`npm run gen:api` (in `web/`) turns it into `web/src/api/schema.d.ts`; CI fails when that
file is out of date, so frontend and backend cannot drift.

Run: uv run python scripts/export_openapi.py [output file]
"""

import json
import sys
from pathlib import Path

from plutos.config import Settings
from plutos.db.session import create_engine, create_sessionmaker
from plutos.secrets import SecretStore
from plutos.web.api import create_app

ROOT = Path(__file__).resolve().parents[1]


def schema() -> dict[str, object]:
    settings = Settings(web_dir=ROOT / "no-frontend")
    # the engine never connects: building the schema runs no request
    sessions = create_sessionmaker(create_engine(settings.database_url))
    return create_app(settings, sessions, SecretStore(settings.data_dir)).openapi()


def main(argv: list[str]) -> None:
    target = Path(argv[0]) if argv else ROOT / "web" / "openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(schema(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {target}")


if __name__ == "__main__":
    main(sys.argv[1:])
