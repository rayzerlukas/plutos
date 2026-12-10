"""Writes `answers.json`: what an Electrum server would answer for a small made-up wallet.

    uv run python tests/unit/samples/electrum/make_samples.py

The wallet is the published test wallet of BIP 84 (the words "abandon … about"), so its
addresses are nobody's. Every transaction and every block below is made up and is not
on the block chain: the amounts are round, the senders are hashes of a sentence. A
transaction cannot be typed by hand (its id is the hash of its bytes), so the list is
written here by hand and this script only puts it into the protocol's format.

The moves the wallet check must find in it:

| Block   | Time (UTC)        | What happens                                        | Coins     |
|---------|-------------------|-----------------------------------------------------|-----------|
| 977100  | 23 Nov 2026 10:15 | 250,000 arrive on the first receive address         | +250,000  |
| 978185  | 30 Nov 2026 23:30 | 240,000 arrive on the second (1 Dec in Berlin)      | +240,000  |
| 978410  | 2 Dec 2026 14:00  | the first coins are spent: 100,000 to someone else, | -101,000  |
|         |                   | 149,000 back as change, 1,000 fee                   |           |
| 978660  | 4 Dec 2026 09:00  | one transaction pays two receive addresses          | +80,000   |
| (none)  |                   | 10,000 on the fifth address, not in a block yet     | waits     |

Held after them: 469,000 hundred-millionths, 0.00469 BTC.
"""

import datetime as dt
import hashlib
import json
from pathlib import Path

from embit.script import Script
from embit.transaction import Transaction, TransactionInput, TransactionOutput

from plutos.collectors import wallet

KEY = (
    "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUU"
    "kgDKf31mGDtKsAYz2oz2AGutZYs"
)
(ACCOUNT,) = wallet.accounts(KEY)
RECEIVE, CHANGE = 0, 1


def made_up(words: str) -> bytes:
    return hashlib.sha256(words.encode()).digest()


def someone(words: str) -> Script:
    """An address of nobody: a pay-to-witness-key script over the hash of a sentence."""
    return Script(b"\x00\x14" + made_up(words)[:20])


def own(chain: int, index: int) -> Script:
    return Script(ACCOUNT.script(chain, index))


def from_outside(words: str) -> TransactionInput:
    return TransactionInput(made_up(words), 0)


def header(height: int, time: dt.datetime) -> str:
    """80 bytes laid out like a block header; only the time is read."""
    return (
        (0x20000000).to_bytes(4, "little")
        + made_up(f"made-up block before {height}")
        + made_up(f"made-up transactions of {height}")
        + int(time.timestamp()).to_bytes(4, "little")
        + (0x17020000).to_bytes(4, "little")
        + bytes(4)
    ).hex()


def utc(*parts: int) -> dt.datetime:
    return dt.datetime(*parts, tzinfo=dt.UTC)


first = Transaction(
    vin=[from_outside("made-up sender 1")],
    vout=[TransactionOutput(250_000, own(RECEIVE, 0)), TransactionOutput(613_000, someone("a"))],
)
second = Transaction(
    vin=[from_outside("made-up sender 2")],
    vout=[TransactionOutput(77_000, someone("b")), TransactionOutput(240_000, own(RECEIVE, 1))],
)
spend = Transaction(
    vin=[TransactionInput(first.txid(), 0)],
    vout=[TransactionOutput(100_000, someone("c")), TransactionOutput(149_000, own(CHANGE, 0))],
)
double = Transaction(
    vin=[from_outside("made-up sender 3")],
    vout=[TransactionOutput(50_000, own(RECEIVE, 2)), TransactionOutput(30_000, own(RECEIVE, 3))],
)
waiting = Transaction(
    vin=[from_outside("made-up sender 4")],
    vout=[TransactionOutput(10_000, own(RECEIVE, 4))],
)

BLOCKS = {
    977100: utc(2026, 11, 23, 10, 15),
    978185: utc(2026, 11, 30, 23, 30),
    978410: utc(2026, 12, 2, 14, 0),
    978660: utc(2026, 12, 4, 9, 0),
}
IN_BLOCK = {first: 977100, second: 978185, spend: 978410, double: 978660, waiting: 0}
ON_ADDRESS = {
    (RECEIVE, 0): [first, spend],
    (RECEIVE, 1): [second],
    (RECEIVE, 2): [double],
    (RECEIVE, 3): [double],
    (RECEIVE, 4): [waiting],
    (CHANGE, 0): [spend],
}

answers = {
    "about": "Made up: see make_samples.py next to this file. Not on the block chain.",
    "blockchain.scripthash.get_history": {
        wallet.script_hash(ACCOUNT.script(chain, index)): [
            {"tx_hash": tx.txid().hex(), "height": IN_BLOCK[tx]} for tx in transactions
        ]
        for (chain, index), transactions in ON_ADDRESS.items()
    },
    "blockchain.transaction.get": {tx.txid().hex(): tx.serialize().hex() for tx in IN_BLOCK},
    "blockchain.block.header": {
        str(height): header(height, time) for height, time in BLOCKS.items()
    },
}

if __name__ == "__main__":
    out = Path(__file__).with_name("answers.json")
    out.write_text(json.dumps(answers, indent=2) + "\n")
    print(f"{out.name}: {len(IN_BLOCK)} transactions, {len(BLOCKS)} blocks")
