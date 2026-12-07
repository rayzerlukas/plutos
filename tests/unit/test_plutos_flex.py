"""The IBKR Flex collector against hand-written sample answers (tests/unit/samples)."""

import datetime as dt
import logging
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from plutos import jobs
from plutos.collectors import flex
from plutos.config import Settings
from plutos.db.models import (
    Dividend,
    DividendKind,
    ExchangeRate,
    Instrument,
    Kind,
    Listing,
    NetWorthDay,
    Position,
    Trade,
)
from plutos.runs import RunHandle
from plutos.secrets import SecretStore

SAMPLES = Path(__file__).parent / "samples"
REPORT = (SAMPLES / "flex_report.xml").read_bytes()
SENT = (SAMPLES / "flex_send_request.xml").read_bytes()
IN_PROGRESS = (SAMPLES / "flex_in_progress.xml").read_bytes()
INVALID_TOKEN = (SAMPLES / "flex_invalid_token.xml").read_bytes()

TOKEN = "made-up-flex-token-000111222333"
QUERY_ID = "7654321"


class FakeIbkr:
    """Answers the two-step request from a script of GetStatement answers."""

    def __init__(self, statements: list[bytes], send: bytes = SENT) -> None:
        self.statements = list(statements)
        self.send = send
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/SendRequest"):
            return httpx.Response(200, content=self.send)
        return httpx.Response(200, content=self.statements.pop(0))

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


async def no_pause(seconds: float) -> None:
    PAUSES.append(seconds)


PAUSES: list[float] = []


@pytest.fixture(autouse=True)
def _reset_pauses():
    PAUSES.clear()


def handle() -> RunHandle:
    return RunHandle(1, jobs.IBKR_FLEX_REPORT)


# --- reading the report ---


def test_parse_reads_lines_trades_dividends_rates_and_days():
    report = flex.parse(REPORT)
    assert (report.from_date, report.to_date) == (dt.date(2025, 12, 5), dt.date(2026, 12, 4))

    # six open lines; the single-lot row that repeats Nvidia is left out
    assert len(report.positions) == 6
    nvidia = next(p for p in report.positions if p.line.isin == "US67066G1040")
    assert nvidia.line == flex.Line("US67066G1040", "NASDAQ", "USD")
    assert (nvidia.quantity, nvidia.mark_price, nvidia.fx_to_eur) == (
        Decimal("11"),
        Decimal("158"),
        Decimal("0.93"),
    )

    # shares and funds only: the currency conversion and the crypto trade are left out
    assert len(report.trades) == 10
    assert {t.line.exchange for t in report.trades} == {"NASDAQ", "NYSE", "IBIS", "SBF"}
    sell = next(t for t in report.trades if t.transaction_id == "7000000011")
    assert (sell.quantity, sell.net_cash, sell.trade_date) == (
        Decimal("-3"),
        Decimal("479"),
        dt.date(2026, 12, 2),
    )

    # dividends with their tax; the deposit and the tax on interest are left out
    assert [(d.kind, d.amount) for d in report.dividends] == [
        (DividendKind.DIVIDEND, Decimal("1.4")),
        (DividendKind.TAX, Decimal("-0.21")),
        (DividendKind.IN_LIEU, Decimal("0.42")),
    ]

    # only euros per dollar: no line is in pounds, and the reverse rate is not needed
    assert {currency for currency, _, _ in report.rates} == {"USD"}
    assert len(report.rates) == 10

    assert len(report.stock_days) == 12
    assert report.stock_days[-1] == (dt.date(2026, 12, 4), Decimal("4539.74"))


def test_parse_tells_companies_from_funds_by_ibkrs_sub_category():
    report = flex.parse(REPORT)
    kinds = {s.symbol: s.kind for s in report.securities.values()}
    assert kinds["GDX"] is Kind.FUND
    assert kinds["NVDA"] is Kind.COMPANY
    assert "EUR.USD" not in kinds


def test_parse_refuses_what_it_cannot_use():
    with pytest.raises(flex.FlexError, match="not readable"):
        flex.parse(b"<FlexQueryResponse><oops")
    with pytest.raises(flex.FlexError, match="2 accounts"):
        flex.parse(
            b"<FlexQueryResponse><FlexStatements><FlexStatement/><FlexStatement/>"
            b"</FlexStatements></FlexQueryResponse>"
        )
    dollars = REPORT.replace(
        b'model="" currency="EUR" reportDate', b'model="" currency="USD" reportDate'
    )
    with pytest.raises(flex.FlexError, match="kept in USD"):
        flex.parse(dollars)
    with pytest.raises(flex.FlexError, match="not plain XML"):
        flex.parse(b'<!DOCTYPE x [<!ENTITY a "b">]><FlexQueryResponse/>')


# --- asking for the report ---


async def test_fetch_asks_then_collects_with_the_reference_code():
    ibkr = FakeIbkr([REPORT])
    run = handle()
    async with ibkr.client() as http:
        data = await flex.fetch(http, TOKEN, QUERY_ID, run, no_pause)
    assert data == REPORT
    first, second = ibkr.requests
    assert first.url.path.endswith("/FlexWebService/SendRequest")
    assert dict(first.url.params) == {"t": TOKEN, "q": QUERY_ID, "v": "3"}
    assert second.url.path.endswith("/FlexWebService/GetStatement")
    assert dict(second.url.params) == {"t": TOKEN, "q": "1234567890", "v": "3"}
    assert all(r.headers["user-agent"].startswith("plutos/") for r in ibkr.requests)
    assert run.usage == {"requests": 2, "attempts": 1}
    assert not run.warning
    assert PAUSES == [flex.WAIT_SECONDS]  # never two requests within a second


async def test_fetch_asks_again_while_the_report_is_in_progress():
    ibkr = FakeIbkr([IN_PROGRESS, IN_PROGRESS, REPORT])
    run = handle()
    async with ibkr.client() as http:
        data = await flex.fetch(http, TOKEN, QUERY_ID, run, no_pause)
    assert data == REPORT
    assert run.usage == {"requests": 4, "attempts": 3}
    assert not run.warning
    assert len(PAUSES) == 3 and min(PAUSES) >= 1.0


async def test_a_report_that_takes_many_tries_is_a_warning():
    ibkr = FakeIbkr([IN_PROGRESS] * 4 + [REPORT])
    run = handle()
    async with ibkr.client() as http:
        await flex.fetch(http, TOKEN, QUERY_ID, run, no_pause)
    assert run.warning
    assert run.usage["attempts"] == 5


async def test_fetch_gives_up_when_the_report_never_comes():
    ibkr = FakeIbkr([IN_PROGRESS] * flex.MAX_ATTEMPTS)
    async with ibkr.client() as http:
        with pytest.raises(flex.FlexError, match="not finished the report after 12 tries"):
            await flex.fetch(http, TOKEN, QUERY_ID, handle(), no_pause)


async def test_a_refusal_is_reported_in_ibkrs_words_without_the_token():
    echo = INVALID_TOKEN.replace(b"Token is invalid.", f"Token {TOKEN} is invalid.".encode())
    ibkr = FakeIbkr([], send=echo)
    async with ibkr.client() as http:
        with pytest.raises(flex.FlexError) as error:
            await flex.fetch(http, TOKEN, QUERY_ID, handle(), no_pause)
    assert "code 1015" in str(error.value)
    assert "is invalid" in str(error.value)
    assert TOKEN not in str(error.value)
    assert len(ibkr.requests) == 1  # no second request after a refusal


async def test_the_token_never_reaches_a_log(caplog, app_logging):
    """IBKR takes the token in the request address, and httpx logs every address it
    asks. With the app's logging set up, that line is never written."""
    caplog.set_level(logging.DEBUG)
    async with FakeIbkr([IN_PROGRESS, REPORT]).client() as http:
        await flex.fetch(http, TOKEN, QUERY_ID, handle(), no_pause)
    assert TOKEN not in caplog.text
    assert "SendRequest" not in caplog.text

    # the check has teeth: without the app's setting the address is logged
    logging.getLogger("httpx").setLevel(logging.INFO)
    async with FakeIbkr([REPORT]).client() as http:
        await flex.fetch(http, TOKEN, QUERY_ID, handle(), no_pause)
    assert TOKEN in caplog.text


@pytest.mark.parametrize(
    "answer",
    [httpx.Response(503, content=b"busy"), httpx.ConnectError("no route to host")],
    ids=["http-error", "no-connection"],
)
async def test_network_failures_never_carry_the_address(answer):
    def transport(request: httpx.Request) -> httpx.Response:
        if isinstance(answer, Exception):
            raise answer
        return answer

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
        with pytest.raises(flex.FlexError) as error:
            await flex.fetch(http, TOKEN, QUERY_ID, handle(), no_pause)
    text = str(error.value)
    assert (
        TOKEN not in text
        and QUERY_ID not in text
        and "http" not in text.lower().replace("http status", "")
    )
    assert error.value.__cause__ is None  # nothing with the address is chained


# --- storing, and the whole job ---


def context(sessions, tmp_path, ibkr: FakeIbkr, *, keys: bool = True) -> jobs.JobContext:
    secrets = SecretStore(tmp_path)
    if keys:
        secrets.set("ibkr_flex_token", TOKEN)
        secrets.set("ibkr_flex_query_id", QUERY_ID)
    return jobs.JobContext(
        settings=Settings(data_dir=tmp_path),
        sessions=sessions,
        secrets=secrets,
        claude=lambda key: pytest.fail("no Claude in a collector"),
        http=ibkr.client,
        pause=no_pause,
    )


async def test_the_job_stores_the_report(sessions, tmp_path):
    run = handle()
    await jobs.ibkr_flex_report(context(sessions, tmp_path, FakeIbkr([IN_PROGRESS, REPORT])), run)
    assert run.result == "6 positions read, report up to 4 Dec 2026"
    assert run.usage["requests"] == 3

    async with sessions() as session:
        instruments = {i.isin: i for i in (await session.scalars(select(Instrument))).all()}
        listings = {
            (li.isin, li.exchange): li for li in (await session.scalars(select(Listing))).all()
        }
        positions = (await session.scalars(select(Position))).all()
        trades = (await session.scalars(select(Trade))).all()
        dividends = (await session.scalars(select(Dividend))).all()
        rates = (await session.scalars(select(ExchangeRate))).all()
        days = (await session.scalars(select(NetWorthDay).order_by(NetWorthDay.day))).all()

    # one instrument per ISIN: Alphabet's two lines are one, and the sold Uber stays known
    assert set(instruments) == {
        "US22788C1053",
        "US02079K3059",
        "IE00BQQP9F84",
        "DE000MADEUP1",
        "US67066G1040",
        "US90353T1007",
    }
    assert instruments["IE00BQQP9F84"].kind is Kind.FUND
    assert instruments["US67066G1040"].name == "NVIDIA CORP"
    assert instruments["US67066G1040"].main_symbol is None  # found later, by the price collector
    assert len(listings) == 7
    assert listings["US02079K3059", "IBIS"].symbol == "ABEA"
    assert listings["US02079K3059", "NASDAQ"].symbol == "GOOGL"
    assert all(li.price_symbol is None for li in listings.values())

    assert len(positions) == 6  # Uber was sold: no open line
    held = {p.listing_id: p.quantity for p in positions}
    assert held[listings["US67066G1040", "NASDAQ"].id] == Decimal("11")
    assert len(trades) == 10
    assert len(dividends) == 3
    assert {(r.currency, r.source) for r in rates} == {("USD", "ibkr_flex")}
    assert len(rates) == 10
    assert days[0].day == dt.date(2026, 11, 19)
    assert days[-1].stocks == Decimal("4539.74")


async def test_running_it_again_changes_nothing_and_replaces_the_open_lines(sessions, tmp_path):
    await jobs.ibkr_flex_report(context(sessions, tmp_path, FakeIbkr([REPORT])), handle())
    async with sessions() as session:  # the price collector improved a name meanwhile
        instrument = await session.get_one(Instrument, "US67066G1040")
        instrument.name, instrument.main_symbol = "NVIDIA Corporation", "NVDA.US"
        await session.commit()

    # next day's report: Musterwerk is sold, a day is added, one stock value is corrected
    later = REPORT.replace(
        b'position="10" markPrice="12.4"', b'position="0" markPrice="12.4"'
    ).replace(b'stock="4520.00"', b'stock="4521.00"')
    await jobs.ibkr_flex_report(context(sessions, tmp_path, FakeIbkr([later])), handle())

    async with sessions() as session:
        assert len((await session.scalars(select(Position))).all()) == 5
        assert len((await session.scalars(select(Trade))).all()) == 10
        assert len((await session.scalars(select(Dividend))).all()) == 3
        assert len((await session.scalars(select(Listing))).all()) == 7
        instrument = await session.get_one(Instrument, "US67066G1040")
        assert (instrument.name, instrument.main_symbol) == ("NVIDIA Corporation", "NVDA.US")
        day = await session.get_one(NetWorthDay, dt.date(2026, 12, 3))
        assert day.stocks == Decimal("4521.00")


async def test_the_account_number_is_never_stored(sessions, tmp_path):
    await jobs.ibkr_flex_report(context(sessions, tmp_path, FakeIbkr([REPORT])), handle())
    async with sessions() as session:
        for model in (Instrument, Listing, Position, Trade, Dividend):
            for row in (await session.scalars(select(model))).all():
                values = " ".join(str(v) for v in vars(row).values())
                assert "U0000000" not in values and "made-up" not in values


async def test_without_keys_the_job_says_so_and_asks_nothing(sessions, tmp_path):
    ibkr = FakeIbkr([REPORT])
    with pytest.raises(jobs.JobError, match="not set in Settings"):
        await jobs.ibkr_flex_report(context(sessions, tmp_path, ibkr, keys=False), handle())
    assert ibkr.requests == []
