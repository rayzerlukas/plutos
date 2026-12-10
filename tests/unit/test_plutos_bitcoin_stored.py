"""Bitcoin from the sample answers to the pages: the wallet check reads the made-up
wallet from the fake Electrum server, the price refresh stores the sample prices, and
`portfolio.load` and the API show what comes out, against hand calculations. A cost the
owner typed in is stored, survives a new start and moves paid and performance.
"""

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest
from conftest import ELECTRUM_SERVER, WALLET_KEY
from sqlalchemy import select

from plutos import jobs, portfolio
from plutos.claude import holdings
from plutos.collectors import eodhd, wallet
from plutos.config import Settings
from plutos.db.models import BITCOIN_ID, BitcoinMove, Kind
from plutos.runs import RunHandle
from plutos.secrets import SecretStore
from plutos.web.api import create_app

TZ = ZoneInfo("Europe/Berlin")
NOW = dt.datetime(2026, 12, 7, 17, 0, tzinfo=TZ)  # the sample quotes are from the day before

# What the made-up wallet did (see samples/electrum/make_samples.py), with the sample
# price of Bitcoin in dollars on that day and the dollars one euro bought:
#   23 Nov   0.0025  arrive          41,786.09   1.1111
#    1 Dec   0.0024  arrive          43,196.59   1.087     (23:30 UTC on 30 Nov)
#    2 Dec   0.00101 are sent out    43,372.90   1.0753
#    4 Dec   0.0008  arrive          43,725.52   1.0753
FIRST = round(0.0025 * 41786.09 / 1.1111, 2)
SECOND = round(0.0024 * 43196.59 / 1.087, 2)
SENT = round(0.00101 * 43372.90 / 1.0753, 2)
THIRD = round(0.0008 * 43725.52 / 1.0753, 2)
HELD = 0.0025 + 0.0024 - 0.00101 + 0.0008  # 0.00469
# the latest quote, $45,837.44 late on 6 Dec, at that day's 1.075 dollars a euro
PRICE_NOW = 45837.44140625 / 1.075
# the coins sent out were the oldest: 0.00149 of the first arrival are left
LEFT_OF_FIRST = 0.00149 / 0.0025


@pytest.fixture
async def stored(sessions, fake_eodhd, fake_electrum, tmp_path, work):
    """Prices and rates from the EODHD samples, then the wallet check on the samples."""
    async with fake_eodhd.client() as http:
        client = eodhd.Client(http, fake_eodhd.key, RunHandle(1, "price_refresh"))
        await eodhd.refresh(sessions, client, {}, with_history=True)
        await eodhd.refresh_market(sessions, client, with_history=True)
    secrets = SecretStore(tmp_path)
    secrets.set("wallet_public_key", WALLET_KEY)
    ctx = jobs.JobContext(
        settings=Settings(data_dir=tmp_path, electrum_server=ELECTRUM_SERVER),
        sessions=sessions,
        secrets=secrets,
        claude=lambda key: pytest.fail("no Claude here"),
        electrum=fake_electrum.connect,
        clock=lambda: NOW,
    )
    run = await work(ctx, jobs.WALLET_CHECK)
    assert run.error is None
    return sessions


async def load(sessions) -> portfolio.Portfolio:
    async with sessions() as session:
        return await portfolio.load(session, NOW, TZ)


def app(sessions, tmp_path) -> httpx.AsyncClient:
    """The web process, started anew: nothing is kept from an earlier one."""
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend")
    made = create_app(settings, sessions, SecretStore(tmp_path))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=made), base_url="http://plutos.test")


async def test_the_estimates_are_the_days_price_in_euros(stored):
    async with stored() as session:
        rows = (await session.scalars(select(BitcoinMove).order_by(BitcoinMove.at))).all()
    assert [float(row.estimated_eur or 0) for row in rows] == [FIRST, SECOND, SENT, THIRD]
    assert (FIRST, SECOND, SENT, THIRD) == (94.02, 95.37, 40.74, 32.53)


async def test_bitcoin_is_net_worth_and_a_position(stored):
    held = await load(stored)
    out = portfolio.positions(held, "All")
    (row,) = out.positions
    assert (row.isin, row.name, row.ticker, row.kind) == (BITCOIN_ID, "Bitcoin", "BTC", "bitcoin")
    assert row.value == pytest.approx(HELD * PRICE_NOW)
    assert out.net_worth == pytest.approx(HELD * PRICE_NOW)
    assert row.paid == pytest.approx(FIRST * LEFT_OF_FIRST + SECOND + THIRD)
    assert [part.label for part in out.by_kind] == ["Bitcoin"]

    worth = portfolio.net_worth(held, "All")
    assert worth.summary is not None
    assert worth.summary.net_worth == pytest.approx(HELD * PRICE_NOW)
    assert worth.summary.added == pytest.approx(FIRST + SECOND - SENT + THIRD)
    by_day = {p.t.astimezone(TZ).date(): p.value for p in worth.points}
    assert by_day[dt.date(2026, 11, 22)] == 0  # the history starts at zero
    assert by_day[dt.date(2026, 11, 23)] == pytest.approx(0.0025 * 41786.09 / 1.1111)
    # the second arrival counts from 1 December, the day its block has in Berlin
    assert by_day[dt.date(2026, 11, 30)] == pytest.approx(0.0025 * 43020.27 / 1.087)
    assert by_day[dt.date(2026, 12, 1)] == pytest.approx(0.0049 * 43196.59 / 1.087)
    assert by_day[dt.date(2026, 12, 2)] == pytest.approx(0.00389 * 43372.90 / 1.0753)
    # Saturday: Bitcoin has a price, at the dollar rate of Friday
    assert by_day[dt.date(2026, 12, 5)] == pytest.approx(HELD * 43901.84 / 1.0753)
    assert worth.points[-1].t == NOW


async def test_the_bitcoin_page_lists_the_arrivals_still_held(stored):
    out = portfolio.position(await load(stored), BITCOIN_ID, "All")
    assert out is not None
    assert out.kind is Kind.BITCOIN
    assert out.shares == pytest.approx(HELD)
    assert out.price == pytest.approx(PRICE_NOW)
    assert [(b.day, round(b.shares, 8), b.typed_in) for b in out.buys] == [
        (dt.date(2026, 12, 4), 0.0008, False),
        (dt.date(2026, 12, 1), 0.0024, False),
        (dt.date(2026, 11, 23), 0.00149, False),  # what is left of the first arrival
    ]
    assert [b.arrival_cost for b in out.buys] == [THIRD, SECOND, FIRST]
    assert out.buys[2].cost == pytest.approx(FIRST * LEFT_OF_FIRST)
    assert all(b.arrival is not None for b in out.buys)
    assert out.stack[0].value == pytest.approx(HELD)


async def test_a_typed_in_cost_survives_a_new_start_and_moves_paid_and_performance(
    stored, tmp_path
):
    before = portfolio.net_worth(await load(stored), "All").summary
    assert before is not None
    async with app(stored, tmp_path) as api:
        page = (await api.get(f"/api/positions/{BITCOIN_ID}?range=All")).json()
        first = page["buys"][-1]  # the oldest arrival
        assert (first["typed_in"], first["arrival_cost"]) == (False, FIRST)
        assert page["paid"] == pytest.approx(FIRST * LEFT_OF_FIRST + SECOND + THIRD)
        saved = await api.put(f"/api/bitcoin/arrivals/{first['arrival']}", json={"cost": 80})
        assert (saved.status_code, saved.json()["cost"]) == (200, 80)
        # the page shows it at once, without waiting for the next load
        page = (await api.get(f"/api/positions/{BITCOIN_ID}?range=All")).json()
        assert page["buys"][-1]["typed_in"] is True

    # a new web process, and the wallet check has run again in between
    async with stored() as session:
        row = await session.get_one(BitcoinMove, first["arrival"])
        assert (row.typed_eur, row.estimated_eur) == (Decimal("80.00"), Decimal(str(FIRST)))
    async with app(stored, tmp_path) as api:
        page = (await api.get(f"/api/positions/{BITCOIN_ID}?range=All")).json()
        oldest = page["buys"][-1]
        assert (oldest["typed_in"], oldest["arrival_cost"]) == (True, 80)
        assert oldest["cost"] == pytest.approx(80 * LEFT_OF_FIRST)
        assert page["paid"] == pytest.approx(80 * LEFT_OF_FIRST + SECOND + THIRD)
        listed = (await api.get("/api/positions?range=All")).json()
        assert listed["paid"] == pytest.approx(80 * LEFT_OF_FIRST + SECOND + THIRD)

    after = portfolio.net_worth(await load(stored), "All").summary
    assert after is not None
    # 14.02 euros less went in on the first day, so the same coins have gained more
    assert after.added == pytest.approx(before.added - (FIRST - 80))
    assert after.net_worth == before.net_worth
    # the first day: 94.02 worth of coins for 80 instead of for 94.02
    assert (1 + after.performance_pct / 100) / (1 + before.performance_pct / 100) == (
        pytest.approx((0.0025 * 41786.09 / 1.1111) / 80 / ((0.0025 * 41786.09 / 1.1111) / FIRST))
    )

    # taking the correction back: the estimate counts again
    async with app(stored, tmp_path) as api:
        back = await api.put(f"/api/bitcoin/arrivals/{first['arrival']}", json={"cost": None})
        assert (back.status_code, back.json()["cost"]) == (200, None)
        page = (await api.get(f"/api/positions/{BITCOIN_ID}?range=All")).json()
        assert (page["buys"][-1]["typed_in"], page["buys"][-1]["arrival_cost"]) == (False, FIRST)


async def test_only_an_arrival_in_the_wallet_can_be_corrected(stored, tmp_path):
    async with stored() as session:
        sent = await session.scalar(select(BitcoinMove.id).where(BitcoinMove.sats < 0))
    async with app(stored, tmp_path) as api:
        for arrival, body, status in (
            (sent, {"cost": 50}, 404),  # coins sent out have no cost to correct
            (999_999, {"cost": 50}, 404),
            (sent, {"cost": 0}, 422),
            (sent, {"cost": -5}, 422),
            (sent, {"cost": "a lot"}, 422),
            (sent, {}, 422),
        ):
            answer = await api.put(f"/api/bitcoin/arrivals/{arrival}", json=body)
            assert answer.status_code == status, body
    async with stored() as session:
        rows = (await session.scalars(select(BitcoinMove))).all()
    assert all(row.typed_eur is None for row in rows)


async def test_removing_the_wallets_key_takes_bitcoin_out_of_net_worth(stored, tmp_path):
    async with app(stored, tmp_path) as api:
        assert (await api.get("/api/positions")).json()["available"] is True
        removed = await api.delete("/api/secrets/wallet_public_key")
        assert removed.json()["is_set"] is False
        assert (await api.get("/api/positions")).json()["available"] is False
        assert (await api.get(f"/api/positions/{BITCOIN_ID}")).status_code == 404
        assert (await api.get("/api/net-worth")).json()["available"] is False


async def test_bitcoin_gets_news_like_a_position_while_coins_are_held(stored, fake_eodhd):
    """The news collector asks for Bitcoin's items, and the news job is told it is held."""

    async def collect() -> eodhd.NewsOutcome:
        async with fake_eodhd.client() as http:
            client = eodhd.Client(http, fake_eodhd.key, RunHandle(2, jobs.NEWS_COLLECT))
            return await eodhd.collect_news(stored, client)

    async with stored() as session:
        held = await holdings.held(session)
    assert [(h.isin, h.name, h.kind, h.ticker) for h in held] == [
        (BITCOIN_ID, "Bitcoin", Kind.BITCOIN, "BTC-USD")
    ]
    outcome = await collect()
    assert (outcome.asked, outcome.nothing) == (1, ["BTC-USD.CC"])  # the samples have none

    async with stored() as session:
        await wallet.forget(session)
        await session.commit()
        assert await holdings.held(session) == []
    assert (await collect()).asked == 0


async def test_demo_mode_refuses_a_correction(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend", demo=True)
    made = create_app(settings, sessions, SecretStore(tmp_path))
    transport = httpx.ASGITransport(app=made)
    async with httpx.AsyncClient(transport=transport, base_url="http://plutos.test") as api:
        answer = await api.put("/api/bitcoin/arrivals/1", json={"cost": 50})
    assert answer.status_code == 409
