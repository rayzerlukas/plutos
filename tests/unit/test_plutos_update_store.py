"""The script that points the app store entry at a release (made-up store files)."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "update_store", Path(__file__).parents[2] / "scripts" / "update_store.py"
)
assert spec and spec.loader
update_store = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_store)

OLD = "sha256:" + "0" * 64
NEW = "sha256:" + "ab" * 32

MANIFEST = """manifestVersion: 1
id: olymp-plutos
# Placeholder until the first release
version: "0.0.0"
port: 8090
"""

COMPOSE = f"""x-plutos: &plutos
  image: ghcr.io/rayzerlukas/plutos:0.0.0@{OLD}
services:
  postgres:
    image: postgres:17-alpine@sha256:{"1" * 64}
  other:
    image: "ghcr.io/rayzerlukas/plutos:0.0.0@{OLD}"
"""


@pytest.fixture
def store(tmp_path: Path) -> Path:
    app = tmp_path / "olymp-plutos"
    app.mkdir()
    (app / "umbrel-app.yml").write_text(MANIFEST)
    (app / "docker-compose.yml").write_text(COMPOSE)
    return tmp_path


def run(store: Path, version: str = "1.2.3", digest: str = NEW) -> int:
    return update_store.main(["--store", str(store), "--version", version, "--digest", digest])


def test_updates_version_and_every_plutos_image(store: Path, capsys: pytest.CaptureFixture[str]):
    assert run(store) == 0
    manifest = (store / "olymp-plutos" / "umbrel-app.yml").read_text()
    compose = (store / "olymp-plutos" / "docker-compose.yml").read_text()
    assert 'version: "1.2.3"\n' in manifest and "manifestVersion: 1" in manifest
    assert compose.count(f"ghcr.io/rayzerlukas/plutos:1.2.3@{NEW}") == 2
    assert OLD not in compose
    assert f"postgres:17-alpine@sha256:{'1' * 64}" in compose  # other images untouched
    assert capsys.readouterr().out.count("updated ") == 2


def test_second_run_changes_nothing(store: Path, capsys: pytest.CaptureFixture[str]):
    assert run(store) == 0
    capsys.readouterr()
    assert run(store) == 0
    assert capsys.readouterr().out == "store already up to date\n"


def test_image_without_digest_gets_one():
    text = "image: ghcr.io/rayzerlukas/plutos:main\n"
    assert update_store.update_compose(text, "2.0.0", NEW) == (
        f"image: ghcr.io/rayzerlukas/plutos:2.0.0@{NEW}\n"
    )


@pytest.mark.parametrize(
    ("version", "digest"),
    [("v1.2.3", NEW), ("1.2", NEW), ("1.2.3", "sha256:abc"), ("1.2.3", "0" * 64)],
)
def test_rejects_bad_input(store: Path, version: str, digest: str):
    assert run(store, version, digest) == 1
    assert (store / "olymp-plutos" / "umbrel-app.yml").read_text() == MANIFEST


def test_fails_without_plutos_image_and_changes_nothing(store: Path):
    compose = store / "olymp-plutos" / "docker-compose.yml"
    compose.write_text("services: {}\n")
    assert run(store) == 1
    assert (store / "olymp-plutos" / "umbrel-app.yml").read_text() == MANIFEST  # not half done


def test_fails_without_single_version_line():
    with pytest.raises(ValueError, match="one version line"):
        update_store.update_manifest("id: x\n", "1.0.0")


def test_fails_when_the_store_is_missing(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert run(tmp_path / "nope") == 1
    assert "does not exist" in capsys.readouterr().err


def test_says_so_when_the_app_is_not_in_the_store_yet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    (tmp_path / "olymp-athena").mkdir()
    assert run(tmp_path) == 1
    err = capsys.readouterr().err
    assert "olymp-plutos does not exist in the store yet" in err
    assert "Traceback" not in err


def test_says_so_when_a_file_of_the_app_is_missing(store: Path, capsys: pytest.CaptureFixture[str]):
    (store / "olymp-plutos" / "docker-compose.yml").unlink()
    assert run(store) == 1
    assert "olymp-plutos/docker-compose.yml is missing" in capsys.readouterr().err
