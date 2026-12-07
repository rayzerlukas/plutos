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

import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum

from embit import bip32, script
from embit.networks import NETWORKS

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
