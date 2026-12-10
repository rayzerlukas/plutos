"""End-to-end test stack: the real image via docker compose, with a fake Anthropic API,
a fake of the statistics offices, a fake EODHD and a fake Electrum server.

Run:  uv run pytest tests/e2e          (needs Docker; builds the image)
Env:  E2E_NO_BUILD=1   use the existing image `plutos:dev`
      E2E_KEEP=1       leave the stack running after the tests (inspect, then
                       `docker compose -p plutos-e2e down -v`)

The stack runs as compose project `plutos-e2e` on ports 18090 (web), 18089 (fake
Anthropic API), 18088 (fake statistics offices), 18087 (fake EODHD), 18086 (what the
fake Electrum server was asked) and 15442 (postgres), with its own volumes, so it never
touches the development stack or its data. No real source is called and no real key is
used.
"""

import os
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = [
    "docker",
    "compose",
    "-p",
    "plutos-e2e",
    "-f",
    str(ROOT / "docker-compose.dev.yml"),
    "-f",
    str(ROOT / "tests/e2e/docker-compose.e2e.yml"),
]
WEB_URL = "http://127.0.0.1:18090"
FAKE_URL = "http://127.0.0.1:18089"
OFFICES_URL = "http://127.0.0.1:18088"
GOOD_KEY = "sk-e2e-made-up-key-0001"  # the one key the fake API accepts
EODHD_URL = "http://127.0.0.1:18087"
EODHD_KEY = "eodhd-e2e-made-up-key-0002"  # the one key the fake EODHD accepts
ELECTRUM_URL = "http://127.0.0.1:18086"
# The public key of the published test wallet of BIP 84 ("abandon ... about"), whose
# made-up history the fake Electrum server answers with. Nobody's wallet.
WALLET_KEY = (
    "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUUkg"
    "DKf31mGDtKsAYz2oz2AGutZYs"
)
WALLET_FIRST_ADDRESS = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"
ENV = {
    "PLUTOS_WEB_PUBLISH_PORT": "18090",
    "PLUTOS_DB_PUBLISH_PORT": "15442",
    "FAKE_ANTHROPIC_PUBLISH_PORT": "18089",
    "FAKE_STATISTICS_PUBLISH_PORT": "18088",
    "FAKE_ANTHROPIC_KEY": GOOD_KEY,
    "FAKE_EODHD_PUBLISH_PORT": "18087",
    "FAKE_EODHD_KEY": EODHD_KEY,
    "FAKE_ELECTRUM_PUBLISH_PORT": "18086",
}


class Stack:
    def __init__(self) -> None:
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("PLUTOS_")} | ENV

    def compose(self, *args: str, check: bool = True, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*COMPOSE, *args],
            env=self.env | env,
            cwd=ROOT,
            check=check,
            text=True,
            capture_output=True,
        )

    def up(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        return self.compose(
            "up", "-d", *args, "--wait", "--wait-timeout", "300", check=False, **env
        )

    def logs(self) -> str:
        result = self.compose("logs", "--no-color", check=False)
        return result.stdout + result.stderr


@pytest.fixture(scope="session")
def stack(tmp_path_factory) -> Iterator[Stack]:
    stack = Stack()
    stack.compose("down", "-v", "--remove-orphans", check=False)  # leftovers of an aborted run
    up = stack.up(*([] if os.environ.get("E2E_NO_BUILD") else ["--build"]))
    try:
        if up.returncode != 0:
            pytest.fail(f"stack did not start:\n{up.stderr}\n--- logs ---\n{stack.logs()[-6000:]}")
        yield stack
    finally:
        log_file = tmp_path_factory.mktemp("e2e") / "compose.log"
        log_file.write_text(stack.logs())
        print(f"\ncompose logs: {log_file}")
        if not os.environ.get("E2E_KEEP"):
            stack.compose("down", "-v", "--remove-orphans", check=False)


@pytest.fixture
def web(stack: Stack) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=WEB_URL, timeout=10) as client:
        yield client


@pytest.fixture
def fake(stack: Stack) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=FAKE_URL, timeout=10) as client:
        yield client


@pytest.fixture
def offices(stack: Stack) -> Iterator[httpx.Client]:
    """The fake of the statistics offices; every office answers again afterwards."""
    with httpx.Client(base_url=OFFICES_URL, timeout=10) as client:
        yield client
        client.post("/mend")


@pytest.fixture
def prices(stack: Stack) -> Iterator[httpx.Client]:
    """The fake EODHD."""
    with httpx.Client(base_url=EODHD_URL, timeout=10) as client:
        yield client


@pytest.fixture
def node(stack: Stack) -> Iterator[httpx.Client]:
    """What the fake Electrum server was asked."""
    with httpx.Client(base_url=ELECTRUM_URL, timeout=10) as client:
        yield client


def wait_for(probe: Callable[[], Any], timeout: float = 60, what: str = "condition") -> Any:
    """Poll until `probe` returns something truthy; fail with `what` after `timeout`."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := probe():
            return result
        time.sleep(0.5)
    pytest.fail(f"timed out waiting for {what}")
