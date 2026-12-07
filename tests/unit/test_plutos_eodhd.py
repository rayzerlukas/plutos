"""The EODHD collector against hand-written sample answers (tests/unit/samples/eodhd)."""

import datetime as dt
import logging
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, update

from plutos import jobs, runs
from plutos.collectors import eodhd, flex, overrides
from plutos.config import Settings
from plutos.db.models import (
    ExchangeRate,
    Instrument,
    Kind,
    Listing,
    Price,
    PriceMoment,
    Quote,
    Run,
    Watched,
)
from plutos.runs import RunHandle
from plutos.secrets import SecretStore

REPO = Path(__file__).parents[2]
SAMPLES = Path(__file__).parent / "samples"
KEY = "made-up-eodhd-key-0123456789abcdef"
OVERRIDES = {("US22788C1053", "IBIS"): "45C.F"}


def handle() -> RunHandle:
    return RunHandle(1, jobs.PRICE_REFRESH)


@pytest.fixture
async def held(sessions):
    """The sample Flex report in the database: six open lines, none priced yet."""
    async with sessions() as session:
        await flex.store(session, flex.parse((SAMPLES / "flex_report.xml").read_bytes()))
    return sessions


async def refresh(sessions, fake, table=OVERRIDES, *, with_history=True, run=None):
    async with fake.client() as http:
        client = eodhd.Client(http, fake.key, run or handle())
        return await eodhd.refresh(sessions, client, table, with_history=with_history)


async def listings(sessions) -> dict[str, Listing]:
    async with sessions() as session:
        return {li.symbol: li for li in (await session.scalars(select(Listing))).all()}


# --- the override list ---


EXAMPLE = REPO / "config" / overrides.FILE_NAME


def test_the_shipped_example_has_the_layout_and_the_sample_datas_one_line(tmp_path):
    (tmp_path / overrides.FILE_NAME).write_text(EXAMPLE.read_text())
    assert overrides.load(tmp_path) == OVERRIDES


async def price_run(sessions, fake_eodhd, data_dir: Path) -> RunHandle:
    """The price refresh as the worker runs it, with this folder as the data folder."""
    run = handle()
    await jobs.price_refresh(context(sessions, data_dir, fake_eodhd), run)
    return run


async def test_without_a_list_in_the_data_folder_nothing_is_overridden(held, fake_eodhd, tmp_path):
    # the example in the repository exists, and the worker does not read it
    assert EXAMPLE.is_file() and overrides.load(tmp_path) == {}
    run = await price_run(held, fake_eodhd, tmp_path)
    assert (await listings(held))["45C"].price_symbol is None
    assert "no price for 45C on IBIS, MWK on IBIS" in (run.result or "")
    assert "45C.F" not in fake_eodhd.paths("eod")


async def test_the_list_in_the_data_folder_is_the_one_that_counts(held, fake_eodhd, tmp_path):
    (tmp_path / overrides.FILE_NAME).write_text("US22788C1053:\n  IBIS: 45C.F\n")
    run = await price_run(held, fake_eodhd, tmp_path)
    found = (await listings(held))["45C"]
    assert (found.price_symbol, found.price_from) == ("45C.F", "override")
    assert "no price for MWK on IBIS" in (run.result or "")


async def test_with_both_files_only_the_data_folders_entries_are_used(held, fake_eodhd, tmp_path):
    # the owner's list names another line; the example's line is not added to it
    (tmp_path / overrides.FILE_NAME).write_text("DE000MADEUP1:\n  IBIS: MWK.F\n")
    assert overrides.load(tmp_path) == {("DE000MADEUP1", "IBIS"): "MWK.F"}
    assert overrides.load(EXAMPLE.parent) == OVERRIDES  # what the example would have added
    await price_run(held, fake_eodhd, tmp_path)
    assert (await listings(held))["45C"].price_symbol is None
    assert "45C.F" not in fake_eodhd.paths("eod")


def test_a_missing_override_list_is_empty_and_a_broken_one_stops_the_run(tmp_path):
    assert overrides.load(tmp_path) == {}
    file = tmp_path / overrides.FILE_NAME
    file.write_text("# nothing yet\n")
    assert overrides.load(tmp_path) == {}
    file.write_text("US22788C1053: 45C.F\n")
    with pytest.raises(jobs.JobError, match="must map an ISIN"):
        overrides.load(tmp_path)
    file.write_text("US22788C1053:\n  IBIS: 'not a listing'\n")
    with pytest.raises(jobs.JobError, match="not a listing like"):
        overrides.load(tmp_path)
    file.write_text("US22788C1053: [unclosed\n")
    with pytest.raises(jobs.JobError, match="not readable YAML"):
        overrides.load(tmp_path)


# --- matching ---


async def test_lines_are_priced_from_the_exchange_they_are_held_on(held, fake_eodhd):
    await refresh(held, fake_eodhd)
    found = await listings(held)
    assert (found["NVDA"].price_symbol, found["NVDA"].price_from) == ("NVDA.US", "isin")
    assert (found["GOOGL"].price_symbol, found["GOOGL"].price_from) == ("GOOGL.US", "isin")
    # the Xetra line of the same paper is priced on Xetra, in euros
    assert (found["ABEA"].price_symbol, found["ABEA"].price_from) == ("ABEA.XETRA", "isin")
    assert (found["GDX"].price_symbol, found["GDX"].price_from) == ("GDX.PA", "isin")
    # one search per ISIN, not per line: Alphabet's two lines share one
    assert sorted(fake_eodhd.paths("search")) == sorted(
        ["US22788C1053", "US02079K3059", "IE00BQQP9F84", "DE000MADEUP1", "US67066G1040"]
    )


async def test_a_line_eodhd_does_not_carry_is_priced_from_the_override_list(held, fake_eodhd):
    outcome = await refresh(held, fake_eodhd)
    crowdstrike = (await listings(held))["45C"]
    assert (crowdstrike.price_symbol, crowdstrike.price_from) == ("45C.F", "override")
    assert "45C on IBIS" not in (outcome.no_price or [])
    async with held() as session:
        closes = (
            await session.scalars(select(Price).where(Price.symbol == "45C.F").order_by(Price.day))
        ).all()
    assert closes[-1].close == Decimal("246.3")


async def test_without_an_entry_there_is_no_fallback_to_another_listing(held, fake_eodhd):
    outcome = await refresh(held, fake_eodhd, table={})
    assert (await listings(held))["45C"].price_symbol is None
    assert outcome.no_price == ["45C on IBIS", "MWK on IBIS"]
    assert "45C.F" not in fake_eodhd.paths("eod") and "45C.STU" not in fake_eodhd.paths("eod")


async def test_an_override_into_another_currency_is_not_used(held, fake_eodhd):
    # the US listing is in dollars, the line in euros: there is no currency conversion
    outcome = await refresh(held, fake_eodhd, table={("US22788C1053", "IBIS"): "CRWD.US"})
    assert (await listings(held))["45C"].price_symbol is None
    assert "45C on IBIS" in (outcome.no_price or [])


async def test_a_line_with_no_listing_at_all_has_no_price_and_warns(held, fake_eodhd, tmp_path):
    (tmp_path / overrides.FILE_NAME).write_text(EXAMPLE.read_text())
    run = await price_run(held, fake_eodhd, tmp_path)
    assert (await listings(held))["MWK"].price_symbol is None
    assert run.warning
    assert run.result == (
        "7 symbols priced · no price for MWK on IBIS · market: 9 of 9 tiles, 11 of 11 sectors"
    )
    assert KEY not in run.result


async def test_the_main_listing_and_the_name_come_from_the_same_lookup(held, fake_eodhd):
    await refresh(held, fake_eodhd)
    async with held() as session:
        found = {i.isin: i for i in (await session.scalars(select(Instrument))).all()}
    nvidia, crowdstrike = found["US67066G1040"], found["US22788C1053"]
    assert (nvidia.name, nvidia.main_symbol, nvidia.main_currency) == (
        "NVIDIA Corporation",
        "NVDA.US",
        "USD",
    )
    assert (crowdstrike.main_symbol, crowdstrike.main_currency) == ("CRWD.US", "USD")
    fund = found["IE00BQQP9F84"]  # no US listing: it keeps none
    assert (fund.name, fund.main_symbol) == ("VanEck Gold Miners UCITS ETF", None)
    assert found["DE000MADEUP1"].name == "MUSTERWERK AG"  # unknown to EODHD: IBKR's name stays
    assert found["US90353T1007"].main_symbol is None  # sold: not looked up


# --- prices, quotes, rates ---


async def test_history_and_quotes_are_stored(held, fake_eodhd):
    run = handle()
    outcome = await refresh(held, fake_eodhd, run=run)
    assert outcome.priced == 7  # six listings (CRWD.US is CrowdStrike's main) and the yardstick
    assert outcome.no_data == []
    async with held() as session:
        prices = (await session.scalars(select(Price))).all()
        quotes = {q.symbol: q for q in (await session.scalars(select(Quote))).all()}
    by_symbol: dict[str, list[Price]] = {}
    for price in prices:
        by_symbol.setdefault(price.symbol, []).append(price)
    assert sorted(by_symbol) == [
        "45C.F", "ABEA.XETRA", "CRWD.US", "GDX.PA", "GOOGL.US", "NVDA.US", "SPY.US",
    ]  # fmt: skip
    assert all(len(rows) == 11 for rows in by_symbol.values())
    first = min(by_symbol["SPY.US"], key=lambda p: p.day)
    assert (first.close, first.adjusted_close) == (Decimal("720"), Decimal("718.21"))

    assert sorted(quotes) == sorted([*by_symbol, "EURUSD.FOREX"])
    assert quotes["NVDA.US"].price == Decimal("159.2")
    assert quotes["NVDA.US"].at == dt.datetime(2026, 12, 7, 15, 45, tzinfo=dt.UTC)
    # 5 searches, 8 histories, 1 request for all quotes
    assert run.usage == {"requests": 14}
    assert len(fake_eodhd.paths("real-time")) == 1


async def test_exchange_rates_ibkrs_stay_and_eodhd_fills_the_other_days(held, fake_eodhd):
    await refresh(held, fake_eodhd)
    async with held() as session:
        rates = {
            r.day: r
            for r in (await session.scalars(select(ExchangeRate))).all()
            if r.currency == "USD"
        }
    # IBKR reported 23 Nov to 4 Dec; EODHD adds the day before and the weekend after
    assert rates[dt.date(2026, 11, 24)].source == "ibkr_flex"
    assert rates[dt.date(2026, 11, 24)].eur_per_unit == Decimal("0.905")
    assert rates[dt.date(2026, 11, 20)].source == "eodhd"
    assert float(rates[dt.date(2026, 11, 20)].eur_per_unit) == pytest.approx(1 / 1.1111)
    assert float(rates[dt.date(2026, 12, 6)].eur_per_unit) == pytest.approx(1 / 1.075)
    assert len(rates) == 12


async def test_later_runs_of_a_day_only_take_quotes(held, fake_eodhd):
    await refresh(held, fake_eodhd)
    fake_eodhd.requests.clear()
    await refresh(held, fake_eodhd, with_history=False)
    assert fake_eodhd.paths("eod") == []
    assert fake_eodhd.paths("search") == ["DE000MADEUP1"]  # the unpriced line is tried again
    assert len(fake_eodhd.paths("real-time")) == 1


async def test_the_next_day_asks_only_for_the_days_since(held, fake_eodhd):
    await refresh(held, fake_eodhd)
    fake_eodhd.requests.clear()
    await refresh(held, fake_eodhd)
    asked = {
        r.url.path.rsplit("/", 1)[1]: r.url.params.get("from")
        for r in fake_eodhd.requests
        if "/eod/" in r.url.path
    }
    assert asked["NVDA.US"] == "2026-11-27"  # a week before the last stored close
    assert asked["EURUSD.FOREX"] == "2026-11-29"


async def test_a_symbol_without_a_quote_is_not_counted(held, fake_eodhd, monkeypatch):
    book = fake_eodhd._sample("real_time.json")
    del book["GDX.PA"]
    monkeypatch.setattr(fake_eodhd, "_sample", lambda name, real=fake_eodhd._sample: (
        book if name == "real_time.json" else real(name)
    ))  # fmt: skip
    outcome = await refresh(held, fake_eodhd)
    assert outcome.priced == 6
    async with held() as session:
        assert await session.get(Quote, "GDX.PA") is None


# --- prices during a day ---

QUOTED = dt.datetime(2026, 12, 7, 15, 45, tzinfo=dt.UTC)
"""The time every sample quote carries."""


async def moments(sessions, symbol: str) -> list[tuple[dt.datetime, Decimal]]:
    async with sessions() as session:
        rows = await session.scalars(
            select(PriceMoment).where(PriceMoment.symbol == symbol).order_by(PriceMoment.at)
        )
        return [(row.at, row.price) for row in rows.all()]


async def test_every_fetch_stores_the_quote_as_a_point_of_its_day(held, fake_eodhd, monkeypatch):
    await refresh(held, fake_eodhd)
    assert await moments(held, "NVDA.US") == [(QUOTED, Decimal("159.2"))]

    # a quarter of an hour later Nvidia has moved; the Paris fund has not traded since
    book = fake_eodhd._sample("real_time.json")
    later = book["NVDA.US"]["timestamp"] + 900
    book["NVDA.US"] = {**book["NVDA.US"], "timestamp": later, "close": 160.4}
    monkeypatch.setattr(fake_eodhd, "_sample", lambda name, real=fake_eodhd._sample: (
        book if name == "real_time.json" else real(name)
    ))  # fmt: skip
    await refresh(held, fake_eodhd, with_history=False)

    assert await moments(held, "NVDA.US") == [
        (QUOTED, Decimal("159.2")),
        (QUOTED + dt.timedelta(minutes=15), Decimal("160.4")),
    ]
    assert await moments(held, "GDX.PA") == [(QUOTED, Decimal("46.4"))]  # the same quote again
    async with held() as session:
        latest = await session.get(Quote, "NVDA.US")
    assert latest is not None and latest.price == Decimal("160.4")


async def test_prices_during_a_day_are_kept_for_a_week(held, fake_eodhd):
    async with held() as session:
        for days in (8, 6):
            at = QUOTED - dt.timedelta(days=days)
            session.add(PriceMoment(symbol="NVDA.US", at=at, price=Decimal("150")))
        await session.commit()
    await refresh(held, fake_eodhd)
    assert [at for at, _ in await moments(held, "NVDA.US")] == [
        QUOTED - dt.timedelta(days=6),
        QUOTED,
    ]


# --- the job, and failures ---


MONDAY = dt.datetime(2026, 12, 7, 17, 0, tzinfo=dt.UTC)
SATURDAY = dt.datetime(2026, 12, 12, 12, 0, tzinfo=dt.UTC)


def context(
    sessions, tmp_path, fake, *, key: str | None = KEY, now: dt.datetime = MONDAY
) -> jobs.JobContext:
    secrets = SecretStore(tmp_path)
    if key:
        secrets.set("eodhd_api_key", key)
    return jobs.JobContext(
        settings=Settings(data_dir=tmp_path),
        sessions=sessions,
        secrets=secrets,
        claude=lambda key: pytest.fail("no Claude in a collector"),
        http=fake.client,
        clock=lambda: now,
    )


async def test_the_first_run_of_a_day_takes_history_the_later_ones_do_not(
    held, fake_eodhd, tmp_path
):
    ctx = context(held, tmp_path, fake_eodhd)
    async with held() as session:
        first = await runs.start(session, jobs.PRICE_REFRESH, "eodhd")
    run = RunHandle(first.id, first.job)
    await jobs.price_refresh(ctx, run)
    await runs.finish(held, run)
    # seven symbols of the lines: there is no override list in this data folder
    assert len(fake_eodhd.paths("eod")) == 7 + len(eodhd.BOARD) + len(eodhd.SECTORS)

    fake_eodhd.requests.clear()
    await jobs.price_refresh(ctx, handle())
    assert fake_eodhd.paths("eod") == []


async def test_at_the_weekend_only_the_first_run_of_a_day_is_a_whole_one(
    held, fake_eodhd, tmp_path
):
    ctx = context(held, tmp_path, fake_eodhd, now=SATURDAY)
    async with held() as session:
        first = await runs.start(session, jobs.PRICE_REFRESH, "eodhd")
    run = RunHandle(first.id, first.job)
    await jobs.price_refresh(ctx, run)
    await runs.finish(held, run)
    assert run.result is not None and "market: 9 of 9 tiles, 11 of 11 sectors" in run.result
    async with held() as session:  # the run was on that Saturday
        await session.execute(update(Run).values(started_at=SATURDAY))
        await session.commit()

    # later that day: the exchanges are closed, Bitcoin trades
    fake_eodhd.requests.clear()
    later = handle()
    await jobs.price_refresh(ctx, later)
    assert later.result == "weekend: 1 of 1 symbols that trade every day priced"
    assert not later.warning
    assert fake_eodhd.paths("real-time") == ["BTC-USD.CC"]
    assert fake_eodhd.paths("eod") == []
    assert later.usage == {"requests": 1}  # one quote; nothing else is asked

    # a listing put on the watchlist has no price yet: the next run is a whole one again
    async with held() as session:
        session.add(Instrument(isin="DE0007164600", name="SAP SE", kind=Kind.COMPANY))
        await session.flush()
        session.add(
            Watched(isin="DE0007164600", symbol="SAP.XETRA", exchange="XETRA", currency="EUR")
        )
        await session.commit()
    fake_eodhd.requests.clear()
    whole = handle()
    await jobs.price_refresh(ctx, whole)
    assert whole.result is not None and "market: 9 of 9 tiles" in whole.result
    assert "SAP.XETRA" in fake_eodhd.paths("eod")


def test_what_trades_every_day_is_told_by_its_exchange():
    assert eodhd.trades_every_day("BTC-USD.CC")
    assert not any(eodhd.trades_every_day(symbol) for symbol in eodhd.SECTORS.values())
    assert [id_ for id_, s in eodhd.BOARD.items() if eodhd.trades_every_day(s)] == ["bitcoin"]


async def test_without_a_key_the_job_says_so_and_asks_nothing(held, fake_eodhd, tmp_path):
    with pytest.raises(jobs.JobError, match="not set in Settings"):
        await jobs.price_refresh(context(held, tmp_path, fake_eodhd, key=None), handle())
    assert fake_eodhd.requests == []


async def test_a_refused_key_fails_without_showing_it(held, fake_eodhd, tmp_path):
    wrong = "wrong-made-up-key-fedcba9876543210"
    with pytest.raises(eodhd.EodhdError) as error:
        await jobs.price_refresh(context(held, tmp_path, fake_eodhd, key=wrong), handle())
    assert "refused the key (HTTP status 401)" in str(error.value)
    assert wrong not in str(error.value)


@pytest.mark.parametrize(
    ("status", "text"), [(429, "request limit"), (500, "HTTP status 500")], ids=["limit", "error"]
)
async def test_other_refusals_are_named(held, fake_eodhd, status, text):
    fake_eodhd.status = status
    with pytest.raises(eodhd.EodhdError, match=text):
        await refresh(held, fake_eodhd)


async def test_the_key_never_reaches_a_log(held, fake_eodhd, caplog, app_logging):
    """EODHD takes the key in the request address; see the same test for IBKR."""
    caplog.set_level(logging.DEBUG)
    outcome = await refresh(held, fake_eodhd)
    assert outcome.priced > 0 and len(fake_eodhd.requests) > 10
    assert KEY not in caplog.text
    assert "api_token" not in caplog.text


async def test_a_network_failure_never_carries_the_address(held):
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timed out: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unreachable)) as http:
        with pytest.raises(eodhd.EodhdError) as error:
            await eodhd.refresh(held, eodhd.Client(http, KEY, handle()), {}, with_history=True)
    assert str(error.value) == "EODHD could not be reached (ConnectTimeout)."
    assert error.value.__cause__ is None


async def test_with_nothing_held_only_the_yardstick_is_priced(sessions, fake_eodhd):
    outcome = await refresh(sessions, fake_eodhd)
    assert outcome.priced == 1
    assert fake_eodhd.paths("eod") == ["SPY.US", "EURUSD.FOREX"]
    assert eodhd.summary(outcome) == "1 symbol priced"


# --- the Market page: board and sectors ---


async def market(sessions, fake, *, with_history=True):
    async with fake.client() as http:
        client = eodhd.Client(http, fake.key, handle())
        return await eodhd.refresh_market(sessions, client, with_history=with_history)


async def test_the_board_and_the_sectors_are_stored_as_more_symbols(sessions, fake_eodhd):
    outcome = await market(sessions, fake_eodhd)
    assert (outcome.tiles, outcome.sectors, outcome.nothing) == (9, 11, [])
    assert eodhd.market_summary(outcome) == "market: 9 of 9 tiles, 11 of 11 sectors"
    async with sessions() as session:
        last = {
            symbol: (day, close)
            for symbol, day, close in await session.execute(
                select(Price.symbol, Price.day, Price.close).order_by(Price.symbol, Price.day)
            )
        }
        quotes = {q.symbol: q for q in (await session.scalars(select(Quote))).all()}
    assert set(last) == {*eodhd.BOARD.values(), eodhd.BRENT, *eodhd.SECTORS.values()}
    assert last["GSPC.INDX"] == (dt.date(2026, 12, 4), Decimal("7297.07"))
    assert last["EURUSD.FOREX"] == (dt.date(2026, 12, 6), Decimal("1.075"))
    assert quotes["BTC-USD.CC"].at == dt.datetime(2026, 12, 6, 22, 47, tzinfo=dt.UTC)
    assert quotes["BTC-USD.CC"].price == Decimal("45837.441406")
    assert quotes["XLK.US"].price == Decimal("232.4")


async def test_gold_and_silver_have_daily_values_only(sessions, fake_eodhd):
    await market(sessions, fake_eodhd)
    async with sessions() as session:
        quoted = set((await session.scalars(select(Quote.symbol))).all())
        gold = await session.scalar(
            select(Price.day).where(Price.symbol == "XAUUSD.FOREX").order_by(Price.day.desc())
        )
    assert "XAUUSD.FOREX" not in quoted and "XAGUSD.FOREX" not in quoted
    assert gold == dt.date(2026, 12, 6)


async def test_brent_comes_from_the_commodities_feed_and_runs_behind(sessions, fake_eodhd):
    await market(sessions, fake_eodhd)
    assert fake_eodhd.paths("commodities") == ["historical/BRENT"]
    async with sessions() as session:
        rows = (
            await session.execute(
                select(Price.day, Price.close)
                .where(Price.symbol == eodhd.BRENT)
                .order_by(Price.day)
            )
        ).all()
        quoted = set((await session.scalars(select(Quote.symbol))).all())
    # the feed answers newest first and ends three trading days before the others
    assert rows[-1] == (dt.date(2026, 12, 1), Decimal("98.28"))
    assert rows[-2] == (dt.date(2026, 11, 30), Decimal("99.13"))
    assert eodhd.BRENT not in quoted


async def test_the_sector_funds_are_quoted_in_one_call(sessions, fake_eodhd):
    await market(sessions, fake_eodhd)
    calls = [r for r in fake_eodhd.requests if r.url.path.startswith("/api/real-time/")]
    assert len(calls) == 2  # the board, then the sectors
    asked = [calls[1].url.path.rsplit("/", 1)[1], *calls[1].url.params["s"].split(",")]
    assert asked == list(eodhd.SECTORS.values()) and len(asked) == 11


async def test_later_runs_of_a_day_take_quotes_only(sessions, fake_eodhd):
    await market(sessions, fake_eodhd)
    fake_eodhd.requests.clear()
    outcome = await market(sessions, fake_eodhd, with_history=False)
    assert fake_eodhd.paths("eod") == [] and fake_eodhd.paths("commodities") == []
    assert len(fake_eodhd.paths("real-time")) == 2
    assert (outcome.tiles, outcome.sectors, outcome.nothing) == (9, 11, [])


async def test_a_symbol_that_delivers_nothing_is_named_and_the_run_warns(
    sessions, fake_eodhd, tmp_path
):
    fake_eodhd.unknown = {"URTH.US", "BRENT", "XLE.US"}
    run = handle()
    await jobs.price_refresh(context(sessions, tmp_path, fake_eodhd), run)
    assert run.warning
    assert run.result == (
        "1 symbol priced · market: 7 of 9 tiles, 10 of 11 sectors"
        " · nothing delivered for URTH.US, BRENT.COMMODITY, XLE.US"
    )
    # nothing is tried a second way: the three have no value at all
    async with sessions() as session:
        stored = set((await session.scalars(select(Price.symbol))).all())
    assert stored.isdisjoint({"URTH.US", eodhd.BRENT, "XLE.US"})

    # and they are asked for again by the next run, also one that takes no history
    fake_eodhd.requests.clear()
    fake_eodhd.unknown = set()
    outcome = await market(sessions, fake_eodhd, with_history=False)
    assert fake_eodhd.paths("eod") == ["URTH.US", "XLE.US"]
    assert outcome.nothing == [] and outcome.tiles == 9
