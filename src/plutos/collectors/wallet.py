"""The wallet: coins that arrived and coins that were sent out, read from the owner's own
Electrum server with the wallet's public key.

The public key typed into Settings, every address worked out of it and every script hash
are treated like a key: they go to the Electrum server and nowhere else. Nothing here
logs them, and every error is worded here, without the key, an address or the server's
own text. The transaction ids are stored (they tell one move from another) and are never
shown, logged or put into a run result.

A run does four things:

1. **The key.** `accounts` reads what was typed: one public key or several, separated by
   spaces. A form that does not say which kind of address the wallet uses is refused
   with the reason; nothing is guessed.
2. **The addresses.** For each account the receive chain (0) and the change chain (1)
   are walked from the first address on, until `GAP` addresses in a row have never been
   used: the rule wallets themselves go by.
3. **The moves.** Every confirmed transaction of those addresses is fetched and added
   up: what it pays to the wallet less what it takes out of it. More than zero is an
   arrival, less is coins sent out (the network fee is part of what left; fees are not
   tracked on their own). The wallet's own change is neither. The day is the day of the
   block. A transaction that is not in a block yet is left for the next run.
4. **The store.** New moves are added and known ones corrected; nothing is ever removed,
   so a server that is still catching up cannot take a typed-in cost away. Each move
   gets what its coins were worth at that day's Bitcoin price, once that price is
   stored: the estimated cost of an arrival until the owner types in what was paid.

The server is the owner's own, so its answers are not checked against the block chain;
only that a transaction is the one that was asked for.
"""

import asyncio
import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from embit import bip32, script
from embit.networks import NETWORKS
from embit.transaction import Transaction
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plutos.collectors import eodhd
from plutos.db.models import BITCOIN_ID, BitcoinMove, ExchangeRate, Instrument, Kind, Price
from plutos.errors import JobError

SOURCE = "bitcoin_node"
GAP = 20
"""Addresses in a row that were never used before a chain counts as walked."""
CHAINS = (0, 1)
"""Receive and change."""

_MAIN = NETWORKS["main"]


# --- the key ---


class Form(StrEnum):
    """The kind of address a wallet uses."""

    LEGACY = "pkh"
    WRAPPED = "sh(wpkh)"
    SEGWIT = "wpkh"
    TAPROOT = "tr"


class KeyRefused(JobError):
    """What was typed is not a public key plutos can read. The message never holds it."""


FORMS = "zpub…, ypub…, or an xpub inside wpkh(…), sh(wpkh(…)), tr(…) or pkh(…)"
PRIVATE = "This is a private key. plutos takes the wallet's public key only: remove it."
NOT_READABLE = "The wallet's public key is not readable: a character is missing or wrong."
NO_KIND = (
    "An xpub alone does not say which kind of address the wallet uses. Type it inside "
    "wpkh(…) for addresses that begin with bc1q, sh(wpkh(…)) for 3…, tr(…) for bc1p or "
    "pkh(…) for 1…."
)
TESTNET = "This is a key of the test network. plutos reads the main network only."
SEVERAL_SIGNERS = "A wallet with several signers is not supported."
OTHER_PATH = (
    "Only an account's public key is supported: after the key nothing, /0/*, /1/* or "
    "/<0;1>/*. plutos works out the receive and the change addresses itself."
)
NOT_SUPPORTED = f"This form of public key is not supported. plutos takes {FORMS}."
TWICE = "The same public key is typed in twice."

_PRIVATE = re.compile(r"(?<![A-Za-z0-9])[xyzYZtuvUV]prv[1-9A-HJ-NP-Za-km-z]")
_KEY = r"(?P<key>[xyzYZtuvUV]pub[1-9A-HJ-NP-Za-km-z]{20,120})"
_BARE = re.compile(rf"^{_KEY}$")
_DESCRIPTOR = re.compile(
    r"^(?P<form>pkh|wpkh|sh\(wpkh|tr)\("
    r"(?:\[[0-9a-fA-F]{8}(?:/[0-9]+['hH]?)*\])?"
    rf"{_KEY}"
    r"(?P<path>(?:/[0-9<>;*'hH]+)*)"
    r"(?P<close>\)+)(?:#[0-9a-z]{8})?$"
)
_FORMS = {
    "pkh": Form.LEGACY,
    "sh(wpkh": Form.WRAPPED,
    "wpkh": Form.SEGWIT,
    "tr": Form.TAPROOT,
}
_PATHS = ("", "/0/*", "/1/*", "/<0;1>/*")
_OWN_PREFIX = {"zpub": Form.SEGWIT, "ypub": Form.WRAPPED}
"""The key forms that name the kind of address themselves (SLIP-132)."""


@dataclass(frozen=True)
class Account:
    """One account of the wallet: its public key and the kind of address it uses."""

    key: bip32.HDKey
    form: Form

    def script(self, chain: int, index: int) -> bytes:
        """The locking script of one address: what a payment to it is made out to."""
        child = self.key.derive([chain, index])
        if self.form is Form.LEGACY:
            return script.p2pkh(child).data
        if self.form is Form.WRAPPED:
            return script.p2sh(script.p2wpkh(child)).data
        if self.form is Form.SEGWIT:
            return script.p2wpkh(child).data
        return script.p2tr(child).data

    def address(self, chain: int, index: int) -> str:
        """The address as a wallet shows it. For tests and the samples: plutos itself
        never shows, logs or stores an address."""
        return str(script.Script(self.script(chain, index)).address(_MAIN))


def _hd_key(text: str) -> bip32.HDKey:
    try:
        key = bip32.HDKey.from_string(text)
    except Exception:
        raise KeyRefused(NOT_READABLE) from None  # the library's text may quote the key
    if key.is_private:
        raise KeyRefused(PRIVATE)
    return key


def _account(part: str) -> Account:
    bare = _BARE.match(part)
    found = bare or _DESCRIPTOR.match(part)
    if found is None:
        raise KeyRefused(NOT_SUPPORTED)
    text = found["key"]
    prefix = text[:4]
    if prefix[0] in "tuvUV":
        raise KeyRefused(TESTNET)
    if prefix[0] in "YZ":
        raise KeyRefused(SEVERAL_SIGNERS)
    if bare:
        if prefix == "xpub":
            raise KeyRefused(NO_KIND)
        return Account(_hd_key(text), _OWN_PREFIX[prefix])
    form = found["form"]
    if len(found["close"]) != form.count("(") + 1 or prefix != "xpub":
        raise KeyRefused(NOT_SUPPORTED)
    if found["path"] not in _PATHS:
        raise KeyRefused(OTHER_PATH)
    return Account(_hd_key(text), _FORMS[form])


def accounts(typed: str) -> list[Account]:
    """The accounts in what was typed into Settings: one public key, or several separated
    by spaces (a wallet that keeps its kinds of address in accounts of their own).
    Raises `KeyRefused` with the reason for a form plutos does not read."""
    if _PRIVATE.search(typed):
        raise KeyRefused(PRIVATE)
    parts = typed.split()
    if not parts:
        raise KeyRefused(NOT_SUPPORTED)
    out = [_account(part) for part in parts]
    seen = {(account.key.to_base58(), account.form) for account in out}
    if len(seen) != len(out):
        raise KeyRefused(TWICE)
    return out


def script_hash(locking_script: bytes) -> str:
    """How the Electrum protocol names an address: the hash of its locking script, with
    the bytes in reverse order."""
    return hashlib.sha256(locking_script).digest()[::-1].hex()


# --- the server ---

PROTOCOL = "1.4"
"""The version of the Electrum protocol plutos speaks."""
TIMEOUT = 30.0
LINE_LIMIT = 16 * 1024 * 1024
"""The longest answer that is read: a transaction as text can be several megabytes."""

NO_SERVER = "The address of the Electrum server is not set (PLUTOS_ELECTRUM_SERVER)."
BAD_ADDRESS = (
    "The address of the Electrum server is not readable. It is host:port or tcp://host:port."
)
NO_SSL = (
    "Only a plain connection to the owner's own Electrum server is supported: "
    "tcp://host:port, not ssl://."
)
NOT_REACHED = "The Electrum server could not be reached."
NO_ANSWER = "The Electrum server did not answer."
REFUSED = "The Electrum server refused a request."
NOT_UNDERSTOOD = "The Electrum server's answer was not understood."
STILL_BEHIND = (
    "The Electrum server does not know a block of the wallet yet. It may still be catching up."
)
UNEXPECTED = "The wallet check stopped on something it did not expect"


class ServerFailed(JobError):
    """The Electrum server could not be asked or its answer was no use. The message is
    one of the fixed sentences above: never the server's own text, which may repeat an
    address or a script hash."""


class Connection(Protocol):
    """An open line to an Electrum server: ask, get the answer."""

    async def ask(self, method: str, *params: object) -> Any: ...

    async def close(self) -> None: ...


def server_address(text: str | None) -> tuple[str, int]:
    """Host and port out of the deployment's setting."""
    if not text or not text.strip():
        raise ServerFailed(NO_SERVER)
    text = text.strip()
    if text.startswith("ssl://"):
        raise ServerFailed(NO_SSL)
    found = re.fullmatch(r"(?:tcp://)?(\[[0-9A-Fa-f:]+\]|[A-Za-z0-9._-]+):([0-9]{1,5})", text)
    if found is None or not 0 < int(found[2]) < 65536:
        raise ServerFailed(BAD_ADDRESS)
    return found[1].strip("[]"), int(found[2])


class Electrum:
    """The Electrum protocol as far as plutos needs it: one request, one answer, each a
    line of JSON on a plain TCP connection."""

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, timeout: float = TIMEOUT
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._timeout = timeout
        self._asked = 0

    async def ask(self, method: str, *params: object) -> Any:
        self._asked += 1
        request = {"jsonrpc": "2.0", "id": self._asked, "method": method, "params": list(params)}
        try:
            self._writer.write(json.dumps(request).encode() + b"\n")
            await asyncio.wait_for(self._writer.drain(), self._timeout)
            while True:
                line = await asyncio.wait_for(self._reader.readline(), self._timeout)
                if not line:
                    raise ServerFailed(NO_ANSWER)
                answer = json.loads(line)
                # a server may send lines nobody asked for (notifications): skipped
                if isinstance(answer, dict) and answer.get("id") == self._asked:
                    break
        except (OSError, TimeoutError, ValueError):
            # no `from`: the library's text may hold the line that was sent
            raise ServerFailed(NO_ANSWER) from None
        if answer.get("error") is not None:
            raise ServerFailed(REFUSED)
        return answer.get("result")

    async def close(self) -> None:
        try:
            self._writer.close()
            await asyncio.wait_for(self._writer.wait_closed(), self._timeout)
        except (OSError, TimeoutError):
            pass  # the answers are in; a line that does not close cleanly changes nothing


async def connect(address: str | None) -> Connection:
    """Open the line to the owner's Electrum server."""
    host, port = server_address(address)
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, limit=LINE_LIMIT), TIMEOUT
        )
    except (OSError, TimeoutError):
        raise ServerFailed(NOT_REACHED) from None
    return Electrum(reader, writer)


# --- the addresses and the moves ---


@dataclass(frozen=True)
class Move:
    """One confirmed transaction of the wallet, added up."""

    txid: str
    height: int
    at: dt.datetime
    sats: int
    """More than zero: coins that arrived. Less: coins sent out, the fee included."""


@dataclass(frozen=True)
class Reading:
    moves: list[Move]
    waiting: int
    """Transactions that are not in a block yet: read by the next run."""
    requests: int


_TXID = re.compile(r"^[0-9a-f]{64}$")


def _history(answer: Any) -> dict[str, int]:
    """The transactions of one address, as `blockchain.scripthash.get_history` answers:
    id and block height (zero or less while the transaction is in no block)."""
    if not isinstance(answer, list):
        raise ServerFailed(NOT_UNDERSTOOD)
    out: dict[str, int] = {}
    for entry in answer:
        txid = entry.get("tx_hash") if isinstance(entry, dict) else None
        height = entry.get("height") if isinstance(entry, dict) else None
        if not isinstance(txid, str) or not _TXID.match(txid) or type(height) is not int:
            raise ServerFailed(NOT_UNDERSTOOD)
        out[txid] = height
    return out


def _transaction(answer: Any, txid: str) -> Transaction:
    """A transaction as `blockchain.transaction.get` answers it. It must be the one that
    was asked for: its id is the hash of what came."""
    try:
        tx = Transaction.from_string(answer)
    except Exception:
        raise ServerFailed(NOT_UNDERSTOOD) from None
    if tx.txid().hex() != txid:
        raise ServerFailed(NOT_UNDERSTOOD)
    return tx


def _block_time(answer: Any) -> dt.datetime:
    """The time in a block's header (`blockchain.block.header`): 80 bytes, the time in
    bytes 68 to 71."""
    try:
        header = bytes.fromhex(answer)
    except (TypeError, ValueError):
        raise ServerFailed(NOT_UNDERSTOOD) from None
    if len(header) != 80:
        raise ServerFailed(NOT_UNDERSTOOD)
    return dt.datetime.fromtimestamp(int.from_bytes(header[68:72], "little"), dt.UTC)


async def read(server: Connection, wallet: list[Account]) -> Reading:
    """Walk the wallet's addresses and add up its confirmed transactions."""
    requests = 1
    await server.ask("server.version", "plutos", PROTOCOL)
    own: set[bytes] = set()
    heights: dict[str, int] = {}
    for account in wallet:
        for chain in CHAINS:
            index = unused = 0
            while unused < GAP:
                locking = account.script(chain, index)
                own.add(locking)
                found = _history(
                    await server.ask("blockchain.scripthash.get_history", script_hash(locking))
                )
                requests += 1
                unused = 0 if found else unused + 1
                heights |= found
                index += 1

    confirmed = {txid: height for txid, height in heights.items() if height > 0}
    transactions: dict[str, Transaction] = {}
    for txid in confirmed:
        transactions[txid] = _transaction(
            await server.ask("blockchain.transaction.get", txid), txid
        )
        requests += 1

    times: dict[int, dt.datetime] = {}
    moves: list[Move] = []
    for txid, tx in transactions.items():
        arrived = sum(out.value for out in tx.vout if out.script_pubkey.data in own)
        left = 0
        for spent in tx.vin:
            # what an input takes out of the wallet is an output of one of the wallet's
            # own transactions: every transaction that pays the wallet is in its history
            before = transactions.get(spent.txid.hex())
            if before is not None and spent.vout < len(before.vout):
                out = before.vout[spent.vout]
                if out.script_pubkey.data in own:
                    left += out.value
        sats = arrived - left
        if sats == 0:
            continue
        height = confirmed[txid]
        if height not in times:
            try:
                times[height] = _block_time(await server.ask("blockchain.block.header", height))
            except ServerFailed as failed:
                if str(failed) == REFUSED:
                    raise ServerFailed(STILL_BEHIND) from None
                raise
            requests += 1
        moves.append(Move(txid, height, times[height], sats))
    moves.sort(key=lambda move: (move.height, move.txid))
    return Reading(moves, waiting=len(heights) - len(confirmed), requests=requests)


# --- the store ---

SATS = 100_000_000
"""Hundred-millionths in one bitcoin."""
PRICE_SYMBOL = eodhd.BOARD["bitcoin"]
"""Bitcoin's price is the Market board's: fetched by the price refresh, in US dollars."""
PRICE_CURRENCY = "USD"


@dataclass(frozen=True)
class Stored:
    arrivals: int
    """New moves that brought coins."""
    sent: int
    """New moves that took coins out."""
    known: int
    """Moves of the wallet in all."""


async def store(session: AsyncSession, reading: Reading, today: dt.date, tz: ZoneInfo) -> Stored:
    """Add the new moves, correct the known ones (a block can be replaced by another),
    fill in what each was worth that day, and make sure Bitcoin has its row in
    `instruments`. No row is removed and a typed-in cost is never touched: a move the
    server no longer names (another wallet's key was typed in, or the server is not
    done catching up) is only marked as not in the wallet, and comes back with its cost
    when the server names it again."""
    known = set((await session.scalars(select(BitcoinMove.txid))).all())
    await session.execute(
        update(BitcoinMove)
        .where(BitcoinMove.txid.not_in([move.txid for move in reading.moves]))
        .values(in_wallet=False)
    )
    for move in reading.moves:
        values = {"height": move.height, "at": move.at, "sats": move.sats, "in_wallet": True}
        await session.execute(
            insert(BitcoinMove)
            .values(txid=move.txid, **values)
            .on_conflict_do_update(index_elements=[BitcoinMove.txid], set_=values)
        )
    new = [move for move in reading.moves if move.txid not in known]
    if reading.moves:
        await session.execute(
            insert(Instrument)
            .values(
                isin=BITCOIN_ID,
                name="Bitcoin",
                kind=Kind.BITCOIN,
                main_symbol=PRICE_SYMBOL,
                main_currency=PRICE_CURRENCY,
            )
            .on_conflict_do_nothing(index_elements=[Instrument.isin])
        )
    await estimate(session, today, tz)
    await session.commit()
    return Stored(
        arrivals=sum(1 for move in new if move.sats > 0),
        sent=sum(1 for move in new if move.sats < 0),
        known=len(reading.moves),
    )


async def correct(session: AsyncSession, arrival: int, cost: Decimal | None) -> bool:
    """Store what the owner typed in as the cost of an arrival, in euros; None takes
    the correction back, so the estimate counts again. False if there is no such
    arrival in the wallet (coins sent out have no cost to correct)."""
    row = await session.get(BitcoinMove, arrival)
    if row is None or row.sats <= 0 or not row.in_wallet:
        return False
    row.typed_eur = cost.quantize(Decimal("0.01")) if cost is not None else None
    await session.commit()
    return True


async def forget(session: AsyncSession) -> None:
    """The wallet's public key was removed from Settings: nothing is in the wallet any
    more as far as plutos knows. The rows and their typed-in costs stay."""
    await session.execute(update(BitcoinMove).values(in_wallet=False))
    await session.commit()


async def estimate(session: AsyncSession, today: dt.date, tz: ZoneInfo) -> None:
    """What the coins of a move were worth at the Bitcoin price of its day, for every
    move that has no such figure yet. A day's price is taken once the day is over, so
    it is the day's close and not a price on the way there; until then the pages go by
    the latest price they have."""
    rows = await session.scalars(select(BitcoinMove).where(BitcoinMove.estimated_eur.is_(None)))
    for row in rows.all():
        day = row.at.astimezone(tz).date()
        if day >= today:
            continue
        close = await session.scalar(
            select(Price.close).where(Price.symbol == PRICE_SYMBOL, Price.day == day)
        )
        rate = await session.scalar(
            select(ExchangeRate.eur_per_unit)
            .where(ExchangeRate.currency == PRICE_CURRENCY, ExchangeRate.day <= day)
            .order_by(ExchangeRate.day.desc())
            .limit(1)
        )
        if close is None or rate is None:
            continue
        worth = Decimal(abs(row.sats)) / SATS * close * rate
        row.estimated_eur = worth.quantize(Decimal("0.01"))


def summary(reading: Reading, stored: Stored) -> str:
    """The run's line for the System page. It says how many, never how much: no amount,
    no address and no transaction id."""
    if not stored.arrivals and not stored.sent:
        text = "No new coins"
    else:
        parts = []
        if stored.arrivals:
            parts.append(f"{stored.arrivals} new arrival{'' if stored.arrivals == 1 else 's'}")
        if stored.sent:
            parts.append(f"{stored.sent} sent out")
        text = ", ".join(parts)
    text += f" · {stored.known} in all"
    if reading.waiting:
        text += f" · {reading.waiting} not in a block yet"
    return text
