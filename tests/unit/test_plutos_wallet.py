"""The wallet check: which addresses it asks the Electrum server for, how it adds the
answers up into arrivals and coins sent out, what it stores, and that the public key,
the addresses and their script hashes reach nothing but the server.

The answers are `samples/electrum/answers.json`: a made-up history of the published
test wallet of BIP 84 (see `make_samples.py` there for the list written by hand).
"""

import asyncio
import datetime as dt
import json
import logging
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from conftest import ELECTRUM_SERVER, WALLET_KEY, FakeElectrum, NoSuchThing
from sqlalchemy import select

from plutos import jobs, schedule
from plutos.app import COLLECTORS
from plutos.collectors import wallet
from plutos.config import Settings
from plutos.db.models import (
    BITCOIN_ID,
    BitcoinMove,
    ExchangeRate,
    Instrument,
    Kind,
    Price,
    Run,
    RunStatus,
)
from plutos.secrets import SecretStore

TZ = ZoneInfo("Europe/Berlin")
NOW = dt.datetime(2026, 12, 6, 22, 0, tzinfo=TZ)
HISTORY = "blockchain.scripthash.get_history"
(ACCOUNT,) = wallet.accounts(WALLET_KEY)


def utc(*parts: int) -> dt.datetime:
    return dt.datetime(*parts, tzinfo=dt.UTC)


def what_came(reading: wallet.Reading) -> list[tuple[int, dt.datetime, int]]:
    return [(move.height, move.at, move.sats) for move in reading.moves]


THE_FOUR = [
    (977100, utc(2026, 11, 23, 10, 15), 250_000),
    (978185, utc(2026, 11, 30, 23, 30), 240_000),
    (978410, utc(2026, 12, 2, 14, 0), -101_000),  # 100,000 to someone else, 1,000 fee
    (978660, utc(2026, 12, 4, 9, 0), 80_000),  # two addresses paid by one transaction
]


# --- the addresses and the moves ---


async def test_the_wallets_transactions_are_added_up_into_arrivals_and_coins_sent(fake_electrum):
    reading = await wallet.read(fake_electrum, [ACCOUNT])
    assert what_came(reading) == THE_FOUR
    assert reading.waiting == 1  # the fifth address was paid, but not in a block yet
    # the change that came back to the wallet is neither an arrival nor sent:
    # 250,000 went in, 100,000 and the fee went out
    assert sum(move.sats for move in reading.moves) == 469_000


async def test_each_chain_is_walked_until_twenty_addresses_in_a_row_were_never_used(
    fake_electrum,
):
    reading = await wallet.read(fake_electrum, [ACCOUNT])
    asked = fake_electrum.of(HISTORY)
    # receive: the fifth address is the last one used, then twenty unused; change: the
    # first is used, then twenty unused
    receive = [wallet.script_hash(ACCOUNT.script(0, index)) for index in range(25)]
    change = [wallet.script_hash(ACCOUNT.script(1, index)) for index in range(21)]
    assert asked == receive + change
    # hello, 46 addresses, four transactions in a block, their four blocks
    assert reading.requests == 1 + 46 + 4 + 4 == len(fake_electrum.asked)
    assert fake_electrum.asked[0] == ("server.version", ("plutos", "1.4"))


async def test_an_address_used_after_a_gap_of_less_than_twenty_is_found(fake_electrum):
    histories = fake_electrum.answers[HISTORY]
    late = histories[wallet.script_hash(ACCOUNT.script(0, 1))]
    histories[wallet.script_hash(ACCOUNT.script(0, 24))] = late  # 19 unused before it
    histories[wallet.script_hash(ACCOUNT.script(0, 45))] = late  # 20 unused before it
    await wallet.read(fake_electrum, [ACCOUNT])
    asked = fake_electrum.of(HISTORY)
    assert wallet.script_hash(ACCOUNT.script(0, 44)) in asked  # 24 was found: on to 44
    assert wallet.script_hash(ACCOUNT.script(0, 45)) not in asked  # and no further


async def test_only_script_hashes_and_transaction_ids_are_sent_to_the_server(fake_electrum):
    await wallet.read(fake_electrum, [ACCOUNT])
    sent = json.dumps(fake_electrum.asked)
    assert WALLET_KEY not in sent
    for chain in wallet.CHAINS:
        for index in range(25):
            assert ACCOUNT.address(chain, index) not in sent
    for method, params in fake_electrum.asked[1:]:
        (param,) = params
        assert method in wallet_methods(), method
        assert isinstance(param, int) or (len(param) == 64 and int(param, 16) >= 0)


def wallet_methods() -> set[str]:
    return {HISTORY, "blockchain.transaction.get", "blockchain.block.header"}


async def test_a_wallet_of_several_accounts_is_read_account_by_account(fake_electrum):
    other = wallet.accounts(f"tr({TAPROOT})")[0]
    reading = await wallet.read(fake_electrum, [ACCOUNT, other])
    assert what_came(reading) == THE_FOUR  # the other account was never used
    assert len(fake_electrum.of(HISTORY)) == 46 + 20 + 20


TAPROOT = (
    "xpub6BgBgsespWvERF3LHQu6CnqdvfEvtMcQjYrcRzx53QJjSxarj2afYWcLteoGVky7D3UKDP9QyrLprQ3V"
    "CECoY49yfdDEHGCtMMj92pReUsQ"
)


async def test_a_transaction_that_is_not_the_one_asked_for_stops_the_read(fake_electrum):
    transactions = fake_electrum.answers["blockchain.transaction.get"]
    first, second, *_ = transactions
    transactions[first] = transactions[second]
    with pytest.raises(wallet.ServerFailed) as failed:
        await wallet.read(fake_electrum, [ACCOUNT])
    assert str(failed.value) == wallet.NOT_UNDERSTOOD


@pytest.mark.parametrize(
    ("method", "answer"),
    [
        (HISTORY, {"not": "a list"}),
        (HISTORY, [{"tx_hash": "zz", "height": 5}]),
        (HISTORY, [{"tx_hash": "ab" * 32, "height": "5"}]),
        ("blockchain.transaction.get", "not hex"),
        ("blockchain.transaction.get", None),
        ("blockchain.block.header", "00" * 79),
        ("blockchain.block.header", 12),
    ],
)
async def test_an_answer_in_another_shape_stops_the_read(fake_electrum, method, answer):
    known = fake_electrum.answers[method]
    key = wallet.script_hash(ACCOUNT.script(0, 0)) if method == HISTORY else next(iter(known))
    known[key] = answer
    with pytest.raises(wallet.ServerFailed) as failed:
        await wallet.read(fake_electrum, [ACCOUNT])
    assert str(failed.value) == wallet.NOT_UNDERSTOOD


async def test_a_block_the_server_does_not_know_yet_is_said_so(fake_electrum):
    del fake_electrum.answers["blockchain.block.header"]["978660"]
    with pytest.raises(wallet.ServerFailed) as failed:
        await wallet.read(fake_electrum, [ACCOUNT])
    assert str(failed.value) == wallet.STILL_BEHIND


# --- the address of the server ---


@pytest.mark.parametrize(
    ("text", "host", "port"),
    [
        ("tcp://electrs.internal:50001", "electrs.internal", 50001),
        ("10.21.21.10:50001", "10.21.21.10", 50001),
        (" umbrel.local:50001 ", "umbrel.local", 50001),
        ("tcp://[fd00::1]:50001", "fd00::1", 50001),
    ],
)
def test_the_servers_address_is_host_and_port(text, host, port):
    assert wallet.server_address(text) == (host, port)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (None, wallet.NO_SERVER),
        ("  ", wallet.NO_SERVER),
        ("ssl://electrum.example:50002", wallet.NO_SSL),
        ("electrum.example", wallet.BAD_ADDRESS),
        ("http://electrum.example:50001", wallet.BAD_ADDRESS),
        ("electrum.example:0", wallet.BAD_ADDRESS),
        ("electrum.example:70000", wallet.BAD_ADDRESS),
        ("user:secret@electrum.example:50001", wallet.BAD_ADDRESS),
    ],
)
def test_an_address_that_is_not_host_and_port_is_refused(text, reason):
    with pytest.raises(wallet.ServerFailed) as failed:
        wallet.server_address(text)
    assert str(failed.value) == reason


# --- the line: the real client against a server on this machine ---


class Line:
    """An Electrum server on 127.0.0.1 that answers from the samples, or misbehaves."""

    def __init__(self, fake: FakeElectrum, mode: str = "answer") -> None:
        self.fake = fake
        self.mode = mode
        self.server: asyncio.Server | None = None

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while line := await reader.readline():
                request = json.loads(line)
                if self.mode == "hang up":
                    break
                if self.mode == "noise":
                    writer.write(b"this is not JSON\n")
                answer: dict[str, object] = {"jsonrpc": "2.0", "id": request["id"]}
                try:
                    if self.mode == "refuse" and request["method"] != "server.version":
                        raise NoSuchThing
                    answer["result"] = self.fake.answer(request["method"], tuple(request["params"]))
                except NoSuchThing:
                    # a real server repeats what it was asked in its error
                    answer["error"] = {"code": 1, "message": f"cannot do {request['params']}"}
                if self.mode == "chatty":  # a line nobody asked for, as servers send them
                    note = {"jsonrpc": "2.0", "method": "blockchain.headers.subscribe"}
                    writer.write(json.dumps(note).encode() + b"\n")
                writer.write(json.dumps(answer).encode() + b"\n")
                await writer.drain()
        finally:
            writer.close()

    async def __aenter__(self) -> str:
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        return f"tcp://127.0.0.1:{port}"

    async def __aexit__(self, *_: object) -> None:
        assert self.server is not None
        self.server.close()
        await self.server.wait_closed()


@pytest.mark.parametrize("mode", ["answer", "chatty"])
async def test_the_client_speaks_the_electrum_protocol_line_by_line(fake_electrum, mode):
    async with Line(fake_electrum, mode) as address:
        server = await wallet.connect(address)
        try:
            reading = await wallet.read(server, [ACCOUNT])
        finally:
            await server.close()
    assert what_came(reading) == THE_FOUR


@pytest.mark.parametrize(
    ("mode", "reason"),
    [("hang up", wallet.NO_ANSWER), ("noise", wallet.NO_ANSWER), ("refuse", wallet.REFUSED)],
)
async def test_a_server_that_fails_is_worded_here_and_never_quoted(fake_electrum, mode, reason):
    async with Line(fake_electrum, mode) as address:
        server = await wallet.connect(address)
        try:
            with pytest.raises(wallet.ServerFailed) as failed:
                await wallet.read(server, [ACCOUNT])
        finally:
            await server.close()
    assert str(failed.value) == reason
    assert failed.value.__cause__ is None  # nothing of the library's or the server's text


async def test_a_server_that_is_not_there_is_said_so():
    async with Line(FakeElectrum()) as address:
        pass  # opened and closed again: nothing listens on that port now
    with pytest.raises(wallet.ServerFailed) as failed:
        await wallet.connect(address)
    assert str(failed.value) == wallet.NOT_REACHED


# --- the job: read, store, estimate ---


@pytest.fixture
def context(sessions, tmp_path, fake_electrum):
    def build(key: str | None = WALLET_KEY, server: str | None = ELECTRUM_SERVER, now=NOW):
        secrets = SecretStore(tmp_path)
        if key:
            secrets.set("wallet_public_key", key)
        return jobs.JobContext(
            settings=Settings(data_dir=tmp_path, electrum_server=server),
            sessions=sessions,
            secrets=secrets,
            claude=lambda key: pytest.fail("the wallet check never calls Claude"),
            http=lambda: pytest.fail("the wallet check asks no web address"),
            electrum=fake_electrum.connect,
            clock=lambda: now,
        )

    return build


async def put_prices(sessions) -> None:
    """Bitcoin's close in dollars on the days of the sample moves, and two dollar rates."""
    closes = {(11, 23): 40_000, (12, 1): 44_000, (12, 2): 50_000, (12, 4): 50_000}
    async with sessions() as session:
        for (month, day), close in closes.items():
            value = Decimal(close)
            when = dt.date(2026, month, day)
            session.add(
                Price(symbol=wallet.PRICE_SYMBOL, day=when, close=value, adjusted_close=value)
            )
        for (month, day), rate in {(11, 20): "0.9", (12, 3): "0.8"}.items():
            session.add(
                ExchangeRate(
                    currency="USD",
                    day=dt.date(2026, month, day),
                    eur_per_unit=Decimal(rate),
                    source="eodhd",
                )
            )
        await session.commit()


async def moves(sessions) -> list[BitcoinMove]:
    async with sessions() as session:
        return list((await session.scalars(select(BitcoinMove).order_by(BitcoinMove.at))).all())


async def test_the_wallet_check_stores_the_moves_with_what_they_were_worth_that_day(
    context, work, sessions, fake_electrum
):
    await put_prices(sessions)
    run = await work(context(), jobs.WALLET_CHECK)
    assert (run.status, run.error) == (RunStatus.OK, None)
    assert run.result == "3 new arrivals, 1 sent out · 4 in all · 1 not in a block yet"
    assert run.usage == {"requests": 55}
    assert fake_electrum.addresses == [ELECTRUM_SERVER]
    assert fake_electrum.closed == 1

    rows = await moves(sessions)
    assert [(row.height, row.at, row.sats) for row in rows] == THE_FOUR
    assert [row.estimated_eur for row in rows] == [
        Decimal("90.00"),  # 0.0025 BTC at $40,000 and €0.90 for a dollar
        Decimal("95.04"),  # 0.0024 BTC at $44,000: 23:30 UTC is already 1 Dec in Berlin
        Decimal("45.45"),  # 0.00101 BTC sent out at $50,000
        Decimal("32.00"),  # 0.0008 BTC at $50,000 and €0.80, the rate from 3 Dec on
    ]
    assert all(row.typed_eur is None and row.in_wallet for row in rows)
    async with sessions() as session:
        bitcoin = await session.get_one(Instrument, BITCOIN_ID)
    assert (bitcoin.name, bitcoin.kind, bitcoin.main_symbol) == (
        "Bitcoin",
        Kind.BITCOIN,
        "BTC-USD.CC",
    )


async def test_a_second_run_adds_nothing_and_leaves_a_typed_in_cost_alone(context, work, sessions):
    await put_prices(sessions)
    await work(context(), jobs.WALLET_CHECK)
    async with sessions() as session:
        first = await session.scalar(select(BitcoinMove).order_by(BitcoinMove.at).limit(1))
        first.typed_eur = Decimal("88.50")
        await session.commit()
    run = await work(context(), jobs.WALLET_CHECK)
    assert run.result == "No new coins · 4 in all · 1 not in a block yet"
    rows = await moves(sessions)
    assert len(rows) == 4
    assert (rows[0].typed_eur, rows[0].estimated_eur) == (Decimal("88.50"), Decimal("90.00"))


async def test_the_estimate_waits_until_the_days_price_is_stored_and_the_day_is_over(
    context, work, sessions
):
    # no price stored at all: the moves are stored without an estimate
    await work(context(), jobs.WALLET_CHECK)
    assert [row.estimated_eur for row in await moves(sessions)] == [None] * 4
    await put_prices(sessions)
    # run on the day of the last arrival: its price that day is not a close yet
    on_the_day = dt.datetime(2026, 12, 4, 18, 0, tzinfo=TZ)
    await work(context(now=on_the_day), jobs.WALLET_CHECK)
    assert [row.estimated_eur is None for row in await moves(sessions)] == [False] * 3 + [True]
    await work(context(), jobs.WALLET_CHECK)
    assert (await moves(sessions))[3].estimated_eur == Decimal("32.00")


async def test_a_transaction_the_server_no_longer_names_counts_nowhere_but_keeps_its_cost(
    context, work, sessions, fake_electrum
):
    await work(context(), jobs.WALLET_CHECK)
    async with sessions() as session:
        first = await session.scalar(select(BitcoinMove).order_by(BitcoinMove.at).limit(1))
        first.typed_eur = Decimal("88.50")
        await session.commit()
    # the key of another wallet is typed in: the server names none of the four for it
    histories = fake_electrum.answers[HISTORY]
    fake_electrum.answers[HISTORY] = {}
    run = await work(context(key=f"tr({TAPROOT})"), jobs.WALLET_CHECK)
    assert run.result == "No new coins · 0 in all"
    rows = await moves(sessions)
    assert [row.in_wallet for row in rows] == [False] * 4
    # the first key again: everything is back, the typed-in cost with it
    fake_electrum.answers[HISTORY] = histories
    run = await work(context(), jobs.WALLET_CHECK)
    assert run.result == "No new coins · 4 in all · 1 not in a block yet"
    rows = await moves(sessions)
    assert [row.in_wallet for row in rows] == [True] * 4
    assert rows[0].typed_eur == Decimal("88.50")


async def test_removing_the_key_takes_the_coins_out_of_the_wallet(context, work, sessions):
    await work(context(), jobs.WALLET_CHECK)
    async with sessions() as session:
        await wallet.forget(session)
    assert [row.in_wallet for row in await moves(sessions)] == [False] * 4


# --- what stops the job before or while it asks ---


async def test_without_the_servers_address_nothing_is_asked(context, work, fake_electrum):
    run = await work(context(server=None), jobs.WALLET_CHECK)
    assert (run.status, run.error) == (RunStatus.FAILED, wallet.NO_SERVER)
    assert fake_electrum.asked == []


async def test_without_the_key_nothing_is_asked(context, work, fake_electrum):
    run = await work(context(key=None), jobs.WALLET_CHECK)
    assert run.status is RunStatus.FAILED
    assert run.error == "The key for this source is not set in Settings."
    assert fake_electrum.asked == []


async def test_a_key_saved_by_hand_in_a_form_that_is_not_read_fails_with_the_reason(
    context, work, tmp_path, fake_electrum
):
    ctx = context()
    # written into the file directly: the Settings page would have refused it
    ctx.secrets.path.write_text(json.dumps({"wallet_public_key": "xpub" + WALLET_KEY[4:]}))
    run = await work(ctx, jobs.WALLET_CHECK)
    assert (run.status, run.error) == (RunStatus.FAILED, wallet.NO_KIND)
    assert fake_electrum.asked == []


def secrets_of_the_wallet() -> list[str]:
    """The key, and every address and script hash the sample wallet is asked for."""
    out = [WALLET_KEY]
    for chain in wallet.CHAINS:
        for index in range(25):
            out.append(ACCOUNT.address(chain, index))
            out.append(wallet.script_hash(ACCOUNT.script(chain, index)))
            out.append(ACCOUNT.script(chain, index).hex())
    return out


@pytest.mark.parametrize("mode", ["answer", "hang up", "noise", "refuse", "wrong", "crash"])
async def test_key_addresses_and_script_hashes_reach_no_run_result_error_or_log(
    context, work, sessions, fake_electrum, caplog, app_logging, mode
):
    caplog.set_level(logging.DEBUG)
    ctx = context()
    if mode == "wrong":
        transactions = fake_electrum.answers["blockchain.transaction.get"]
        first, second, *_ = transactions
        transactions[first] = transactions[second]
    if mode == "crash":
        # something nobody foresaw, with an address in its text
        async def crash(method: str, *params: object):
            raise RuntimeError(f"could not handle {ACCOUNT.address(0, 0)} {params}")

        fake_electrum.ask = crash
    if mode in ("answer", "wrong", "crash"):
        run = await work(ctx, jobs.WALLET_CHECK)
    else:
        async with Line(fake_electrum, mode) as address:
            ctx.settings = Settings(data_dir=ctx.settings.data_dir, electrum_server=address)
            ctx.electrum = wallet.connect
            run = await work(ctx, jobs.WALLET_CHECK)
    expected = {
        "answer": None,
        "hang up": wallet.NO_ANSWER,
        "noise": wallet.NO_ANSWER,
        "refuse": wallet.REFUSED,
        "wrong": wallet.NOT_UNDERSTOOD,
        "crash": f"{wallet.UNEXPECTED} (RuntimeError).",
    }[mode]
    assert run.error == expected
    said = f"{run.result} {run.error} {run.detail} {json.dumps(run.usage)} {caplog.text}"
    for secret in secrets_of_the_wallet():
        assert secret not in said
    # the transaction ids are stored, and shown nowhere either
    for txid in fake_electrum.answers["blockchain.transaction.get"]:
        assert txid not in said
    # no amount of coins in the run's line
    assert "250" not in (run.result or "") and "469" not in (run.result or "")


# --- when it is due ---


def at(hour: int, minute: int) -> dt.datetime:
    return dt.datetime(2026, 12, 7, hour, minute, 30, tzinfo=TZ)


async def test_the_wallet_check_is_due_every_full_hour_once_key_and_server_are_set(
    sessions, tmp_path
):
    secrets = SecretStore(tmp_path)
    named = Settings(data_dir=tmp_path, electrum_server=ELECTRUM_SERVER)
    not_named = Settings(data_dir=tmp_path)

    async def due(settings: Settings, moment: dt.datetime) -> bool:
        async with sessions() as session:
            return jobs.WALLET_CHECK in await schedule.due(session, settings, secrets, moment)

    assert not await due(named, at(9, 10))  # no key yet
    secrets.set("wallet_public_key", WALLET_KEY)
    assert not await due(not_named, at(9, 10))  # the deployment names no server
    assert await due(named, at(9, 10))

    started = await schedule.tick(named, sessions, secrets, at(9, 10))
    assert jobs.WALLET_CHECK in started
    await finish_all(sessions, at(9, 10))
    assert not await due(named, at(9, 50))  # done for this hour
    assert await due(named, at(10, 0))


async def finish_all(sessions, queued: dt.datetime) -> None:
    """Every run is done, and was started at `queued` (the database would say: now)."""
    async with sessions() as session:
        for run in (await session.scalars(select(Run))).all():
            run.status = RunStatus.OK
            run.queued_at = queued
        await session.commit()


def test_the_wallet_check_can_be_run_once_by_hand():
    assert COLLECTORS["wallet"] == jobs.WALLET_CHECK
    assert jobs.JOB_INFO[jobs.WALLET_CHECK] == jobs.JobInfo(
        "Wallet check", "bitcoin_node", ("wallet_public_key",)
    )
