"""Secrets (keys, tokens, the wallet's public key) in the app's data directory.

The Settings page writes them through the API into `<data_dir>/secrets.json`; the worker
reads the file when a job needs a key. A value is never returned by the API, never
logged and never stored in the database: the outside only learns whether it is set and
its last characters.
"""

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from plutos.collectors import wallet

FILE_NAME = "secrets.json"
MAX_LENGTH = 512
ENDING_LENGTH = 4
ENDING_MIN_LENGTH = 12
"""Shorter values show no ending: four characters would be most of the value."""


@dataclass(frozen=True)
class SecretField:
    name: str
    source: str
    """Id of the source it belongs to (`plutos.sources`)."""
    label: str


FIELDS: tuple[SecretField, ...] = (
    SecretField("eodhd_api_key", "eodhd", "API key"),
    SecretField("ibkr_flex_token", "ibkr_flex", "Flex token"),
    SecretField("ibkr_flex_query_id", "ibkr_flex", "Flex query id"),
    SecretField("sec_contact", "sec_edgar", "Contact address"),
    SecretField("wallet_public_key", "bitcoin_node", "Wallet public key"),
    SecretField("anthropic_api_key", "claude", "API key"),
)
FIELD_NAMES = frozenset(f.name for f in FIELDS)


@dataclass(frozen=True)
class SecretStatus:
    field: SecretField
    is_set: bool
    ending: str | None
    """The last characters of a long value; None if not set or too short to show."""


class InvalidSecret(ValueError):
    """The message never contains the value."""


def ending_of(value: str) -> str | None:
    return value[-ENDING_LENGTH:] if len(value) >= ENDING_MIN_LENGTH else None


def clean(name: str, value: str) -> str:
    if name not in FIELD_NAMES:
        raise InvalidSecret("unknown key name")
    value = value.strip()
    if not value:
        raise InvalidSecret("the value is empty")
    if len(value) > MAX_LENGTH:
        raise InvalidSecret(f"the value is longer than {MAX_LENGTH} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise InvalidSecret("the value contains line breaks or control characters")
    if name == "wallet_public_key":
        # refused here already, so a private key or a form plutos cannot read is never
        # stored; the reason says what to type instead and never holds the value
        try:
            wallet.accounts(value)
        except wallet.KeyRefused as refused:
            raise InvalidSecret(str(refused)) from None
    return value


class SecretStore:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / FILE_NAME

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return {k: v for k, v in data.items() if k in FIELD_NAMES and isinstance(v, str) and v}

    def _write(self, data: dict[str, str]) -> None:
        """Replace the file atomically; readable by the app's user only."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".secrets-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:  # mkstemp creates it with 0600
                json.dump(data, f, indent=2, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def get(self, name: str) -> str | None:
        return self._read().get(name)

    def set(self, name: str, value: str) -> SecretStatus:
        value = clean(name, value)
        data = self._read()
        data[name] = value
        self._write(data)
        return self.status_of(name, data)

    def delete(self, name: str) -> SecretStatus:
        if name not in FIELD_NAMES:
            raise InvalidSecret("unknown key name")
        data = self._read()
        if data.pop(name, None) is not None:
            self._write(data)
        return self.status_of(name, data)

    def status_of(self, name: str, data: dict[str, str] | None = None) -> SecretStatus:
        data = self._read() if data is None else data
        field = next(f for f in FIELDS if f.name == name)
        value = data.get(name)
        return SecretStatus(field, value is not None, ending_of(value) if value else None)

    def status(self) -> list[SecretStatus]:
        data = self._read()
        return [self.status_of(f.name, data) for f in FIELDS]
