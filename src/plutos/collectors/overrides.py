"""The listing override list: `<data dir>/listing_overrides.yaml`.

Where EODHD does not carry the exchange a line is held on, the list names the listing to
price it from. The list is the owner's and lies in the app's data folder, next to the
keys; the repository ships only an example of the layout (`config/listing_overrides.yaml`),
which the worker never reads. Tickers appear in the list as data only; no code branches
on one.
"""

import re
from pathlib import Path

import yaml

from plutos.errors import JobError

FILE_NAME = "listing_overrides.yaml"
SYMBOL = re.compile(r"^[A-Za-z0-9_-]{1,24}\.[A-Za-z0-9]{1,12}$")

Overrides = dict[tuple[str, str], str]
"""(ISIN, IBKR exchange) -> EODHD listing, e.g. `45C.F`."""


def load(data_dir: Path) -> Overrides:
    """Read the list from the data folder. A missing file is an empty list; a malformed
    one stops the run."""
    path = data_dir / FILE_NAME
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except yaml.YAMLError:
        raise JobError(f"{FILE_NAME} is not readable YAML.") from None
    if data is None:
        return {}
    out: Overrides = {}
    wrong = JobError(f"{FILE_NAME} must map an ISIN to exchanges, and each exchange to a listing.")
    if not isinstance(data, dict):
        raise wrong
    for isin, exchanges in data.items():
        if not isinstance(isin, str) or not isinstance(exchanges, dict):
            raise wrong
        for exchange, symbol in exchanges.items():
            if not isinstance(exchange, str) or not isinstance(symbol, str):
                raise wrong
            if not SYMBOL.match(symbol):
                raise JobError(f"{FILE_NAME}: {symbol!r} is not a listing like 45C.F.")
            out[isin.strip().upper(), exchange.strip().upper()] = symbol
    return out
