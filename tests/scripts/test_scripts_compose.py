"""The compose files: what runs on this machine and what the server gets."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
SERVICES = ["postgres", "web", "worker"]

pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs docker compose")


def config(file: str, **env: str) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("PLUTOS_", "COMPOSE_"))}
    return subprocess.run(
        ["docker", "compose", "-f", str(ROOT / file), "config", "--format", "json"],
        env=clean | env,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def services_of(file: str, **env: str) -> dict:
    result = config(file, **env)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["services"]


def test_dev_builds_exactly_the_three_services_from_the_working_copy():
    services = services_of("docker-compose.dev.yml")
    assert sorted(services) == SERVICES
    for name in ("worker", "web"):
        assert services[name]["image"] == "plutos:dev"
        assert services[name]["build"]["context"] == str(ROOT)
        assert services[name]["environment"]["PLUTOS_DEMO"] == "false"
    assert services["worker"]["command"] == ["python", "-m", "plutos", "run"]
    assert services["web"]["command"] == ["python", "-m", "plutos", "web"]


def test_demo_mode_is_one_environment_variable():
    services = services_of("docker-compose.dev.yml", PLUTOS_DEMO="true")
    assert services["web"]["environment"]["PLUTOS_DEMO"] == "true"
    assert services["worker"]["environment"]["PLUTOS_DEMO"] == "true"


def test_prod_uses_the_released_image_and_never_builds():
    services = services_of("docker-compose.prod.yml", PLUTOS_VERSION="1.2.3")
    assert sorted(services) == SERVICES
    for name in ("worker", "web"):
        assert services[name]["image"] == "ghcr.io/rayzerlukas/plutos:1.2.3", name
        assert "build" not in services[name], name
    for name, service in services.items():
        assert service.get("restart") == "unless-stopped", name
        assert "healthcheck" in service, name


def test_the_released_stack_has_no_demo_mode():
    # sample data is for development and tests; the released stack cannot be switched to it
    services = services_of("docker-compose.prod.yml", PLUTOS_VERSION="1.2.3", PLUTOS_DEMO="true")
    for name in ("worker", "web"):
        assert "PLUTOS_DEMO" not in services[name]["environment"], name


def test_prod_requires_a_version():
    result = config("docker-compose.prod.yml")
    assert result.returncode != 0
    assert "PLUTOS_VERSION" in result.stderr


@pytest.mark.parametrize("file", ["docker-compose.dev.yml", "docker-compose.prod.yml"])
def test_nothing_is_published_beyond_this_machine(file):
    # plutos has no login of its own: the Umbrel login and the tailnet stand in front of it
    services = services_of(file, PLUTOS_VERSION="1.2.3", PLUTOS_WEB_PUBLISH_PORT="18471")
    for name, service in services.items():
        for port in service.get("ports", []):
            assert port["host_ip"] == "127.0.0.1", (name, port)
    assert [(p["published"], p["target"]) for p in services["web"]["ports"]] == [("18471", 8090)]


@pytest.mark.parametrize("file", ["docker-compose.dev.yml", "docker-compose.prod.yml"])
def test_keys_and_database_live_in_volumes_and_no_key_is_in_the_file(file):
    services = services_of(file, PLUTOS_VERSION="1.2.3")
    for name in ("worker", "web"):  # both see the same data directory
        assert [v["target"] for v in services[name]["volumes"]] == ["/data"], name
        assert services[name]["environment"]["PLUTOS_DATA_DIR"] == "/data"
        secret_like = [k for k in services[name]["environment"] if "KEY" in k or "TOKEN" in k]
        assert secret_like == [], name
    assert services["worker"]["volumes"] == services["web"]["volumes"]
    database = services["postgres"]["volumes"][0]
    assert database["target"] == "/var/lib/postgresql/data"


def test_the_web_service_waits_for_the_workers_migrations():
    for file in ("docker-compose.dev.yml", "docker-compose.prod.yml"):
        web = services_of(file, PLUTOS_VERSION="1.2.3")["web"]
        assert web["depends_on"]["worker"]["condition"] == "service_healthy", file
        assert web["depends_on"]["postgres"]["condition"] == "service_healthy", file


@pytest.mark.parametrize("file", ["docker-compose.dev.yml", "docker-compose.prod.yml"])
def test_the_electrum_server_is_named_from_outside_and_by_nothing_else(file):
    """No server is asked unless the owner names their own."""
    services = services_of(file, PLUTOS_VERSION="1.2.3")
    assert services["worker"]["environment"]["PLUTOS_ELECTRUM_SERVER"] == ""
    named = services_of(file, PLUTOS_VERSION="1.2.3", PLUTOS_ELECTRUM_SERVER="node.test:50001")
    assert named["worker"]["environment"]["PLUTOS_ELECTRUM_SERVER"] == "node.test:50001"
