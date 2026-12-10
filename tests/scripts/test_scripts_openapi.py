"""The exported API description that the frontend's types are generated from."""

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]


def load_script():
    spec = importlib.util.spec_from_file_location(
        "export_openapi", ROOT / "scripts" / "export_openapi.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_export_needs_no_database_and_lists_every_route(tmp_path):
    target = tmp_path / "openapi.json"
    load_script().main([str(target)])
    schema = json.loads(target.read_text())
    assert sorted(schema["paths"]) == [
        "/api/bitcoin/arrivals/{arrival}",
        "/api/coming-up",
        "/api/health",
        "/api/jobs/claude-connection-test",
        "/api/market",
        "/api/market/calendar",
        "/api/market/news",
        "/api/meta",
        "/api/net-worth",
        "/api/news",
        "/api/positions",
        "/api/positions/{isin}",
        "/api/positions/{isin}/brief",
        "/api/positions/{isin}/figures",
        "/api/reports",
        "/api/reports/{isin}",
        "/api/secrets",
        "/api/secrets/{name}",
        "/api/settings",
        "/api/system",
        "/api/watchlist",
        "/api/watchlist/lookup",
        "/api/watchlist/{isin}",
        "/api/watchlist/{isin}/brief",
        "/api/watchlist/{isin}/figures",
    ]


def test_no_response_shape_can_carry_a_secret_value(tmp_path):
    target = tmp_path / "openapi.json"
    load_script().main([str(target)])
    schemas = json.loads(target.read_text())["components"]["schemas"]
    # a secret goes in (SecretIn.value) and only its state comes out
    assert sorted(schemas["SecretOut"]["properties"]) == [
        "ending",
        "is_set",
        "label",
        "name",
        "source",
        "source_name",
    ]
    assert sorted(schemas["SecretIn"]["properties"]) == ["value"]


def test_the_committed_frontend_types_match_the_api(tmp_path):
    """A cheap stand-in for CI's exact check: every route and schema name is in the file."""
    target = tmp_path / "openapi.json"
    load_script().main([str(target)])
    schema = json.loads(target.read_text())
    types = (ROOT / "web" / "src" / "api" / "schema.d.ts").read_text()
    for path in schema["paths"]:
        assert f'"{path}"' in types, path
    for name, definition in schema["components"]["schemas"].items():
        assert re.search(rf"\b{name}: ", types), name
        for field in definition.get("properties", {}):
            assert re.search(rf"\b{field}\??: ", types), (name, field)
