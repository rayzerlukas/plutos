"""Point plutos' app in the olymp app store at a release.

Rewrites `olymp-plutos/umbrel-app.yml` (`version`) and every plutos image reference in
`olymp-plutos/docker-compose.yml` (`ghcr.io/rayzerlukas/plutos:<version>@sha256:<digest>`)
in a checkout of the store repository. Used by the Release workflow; prints what changed.
Needs only the standard library.

Usage:
    uv run python scripts/update_store.py --store ../olymp --version 1.2.3 \
        --digest sha256:<64 hex>
"""

import argparse
import re
import sys
from pathlib import Path

APP = "olymp-plutos"
IMAGE = "ghcr.io/rayzerlukas/plutos"
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


def update_manifest(text: str, version: str) -> str:
    new, count = re.subn(r"(?m)^version:.*$", f'version: "{version}"', text)
    if count != 1:
        raise ValueError(f"umbrel-app.yml: expected one version line, found {count}")
    return new


def update_compose(text: str, version: str, digest: str, image: str = IMAGE) -> str:
    pattern = rf"{re.escape(image)}:[^\s@\"']+(?:@sha256:[0-9a-f]{{64}})?"
    new, count = re.subn(pattern, f"{image}:{version}@{digest}", text)
    if count == 0:
        raise ValueError(f"docker-compose.yml: no {image} image found")
    return new


def update_store(store: Path, version: str, digest: str) -> list[Path]:
    """Update the store checkout; returns the files that changed.

    Both files are worked out before either is written, so a failure changes nothing.
    """
    if not VERSION.match(version):
        raise ValueError(f"not a release version: {version!r}")
    if not DIGEST.match(digest):
        raise ValueError(f"not an image digest: {digest!r}")
    if not store.is_dir():
        raise ValueError(f"the store checkout {store} does not exist")
    app = store / APP
    if not app.is_dir():
        raise ValueError(
            f"{APP} does not exist in the store yet: add the app to the store first, "
            "then release again (or update the store by hand)"
        )
    changes = {
        app / "umbrel-app.yml": lambda t: update_manifest(t, version),
        app / "docker-compose.yml": lambda t: update_compose(t, version, digest),
    }
    pending: dict[Path, str] = {}
    for path, update in changes.items():
        if not path.is_file():
            raise ValueError(f"{APP}/{path.name} is missing in the store")
        old = path.read_text(encoding="utf-8")
        new = update(old)
        if new != old:
            pending[path] = new
    for path, new in pending.items():
        path.write_text(new, encoding="utf-8")
    return list(pending)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Point plutos' app in the olymp store at a release."
    )
    parser.add_argument("--store", type=Path, required=True, help="checkout of the store repo")
    parser.add_argument("--version", required=True, help="released version, X.Y.Z")
    parser.add_argument("--digest", required=True, help="image index digest, sha256:...")
    args = parser.parse_args(argv)
    try:
        changed = update_store(args.store, args.version, args.digest)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for path in changed:
        print(f"updated {path}")
    if not changed:
        print("store already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
