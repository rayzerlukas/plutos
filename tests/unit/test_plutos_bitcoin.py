"""Bitcoin in the pages: net worth, its history, paid, performance, the Positions page
and the Bitcoin page, against hand calculations. The portfolio is put together by hand
here; `test_plutos_bitcoin_stored.py` goes from the sample answers through the database.
"""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from plutos import portfolio, rules
from plutos.db.models import BITCOIN_ID, Kind
from plutos.portfolio import COIN_PRICE, Line, Paper, Portfolio

TZ = ZoneInfo("Europe/Berlin")
NOW = dt.datetime(2026, 6, 6, 12, 0, tzinfo=TZ)  # a Saturday


def day(n: int) -> dt.date:
    return dt.date(2026, 6, n)


# Bitcoin in dollars, at half a euro for a dollar: 50,000, 52,000, 60,000 and 55,000 euros.
# There is no price for day 4 and none yet for today, day 6.
DOLLARS = [(day(1), 100_000.0), (day(2), 104_000.0), (day(3), 120_000.0), (day(5), 110_000.0)]
RATES = {"USD": [(dt.date(2026, 5, 1), 0.5)]}
# 0.01 arrives on day 1, 0.02 on day 3 (1,150 typed in as paid), 0.015 is sent on day 5
MOVES = [
    rules.CoinMove(ref=1, day=day(1), coins=0.01, worth=500.0),
    rules.CoinMove(ref=2, day=day(3), coins=0.02, worth=1200.0, typed=1150.0),
    rules.CoinMove(ref=3, day=day(5), coins=-0.015, worth=825.0),
]
COMPANY = "US0000000001"


def book(moves=MOVES, *, stocks: bool = False) -> Portfolio:
    out = Portfolio(now=NOW, tz=TZ, closes={COIN_PRICE: DOLLARS}, rates=RATES)
    if stocks:
        # ten shares bought on day 1 for 1,000 euros; IBKR's value for the five weekdays
        out.papers[COMPANY] = Paper(COMPANY, "Musterwerk", Kind.COMPANY, "MUW.US", "USD")
        out.lines.append(Line(COMPANY, "NASDAQ", "MUW", "USD", 10, "MUW.US"))
        out.trades.append(rules.Trade(f"{COMPANY}/NASDAQ/USD", day(1), 10, -2000.0, 0.5))
        out.closes["MUW.US"] = [(day(n), 200.0 + 2 * (n - 1)) for n in range(1, 6)]
        out.stock_days = [(day(n), 1000.0 + 10 * (n - 1)) for n in range(1, 6)]
    portfolio.hold_coins(out, moves)
    return out


def by_day(out) -> dict[dt.date, float]:
    return {p.t.astimezone(TZ).date(): round(p.value, 6) for p in out.points}


def test_bitcoin_alone_is_net_worth():
    out = portfolio.net_worth(book(), "All")
    assert out.available and out.summary is not None
    assert by_day(out) == {
        dt.date(2026, 5, 31): 0.0,  # the history starts at zero
        day(1): 500.0,  # 0.01 x 50,000
        day(2): 520.0,
        day(3): 1800.0,  # 0.03 x 60,000
        day(5): 825.0,  # 0.015 x 55,000
        day(6): 825.0,  # today, at the latest price
    }
    assert out.points[-1].t == NOW  # today's value is of this moment
    assert out.summary.net_worth == pytest.approx(825.0)
    assert out.summary.added == pytest.approx(825.0)  # 500 + 1,150 paid, 825 taken out
    # 1.04 x (1800 / 1670) x (1650 / 1800): see the rules' example
    assert out.summary.performance_pct == pytest.approx(2.754491, abs=1e-5)


def test_a_typed_in_cost_moves_paid_and_performance():
    estimated = [MOVES[0], rules.CoinMove(ref=2, day=day(3), coins=0.02, worth=1200.0), MOVES[2]]
    before = portfolio.net_worth(book(estimated), "All").summary
    after = portfolio.net_worth(book(), "All").summary
    assert before is not None and after is not None
    assert before.performance_pct == pytest.approx(-0.232558, abs=1e-5)
    assert after.performance_pct == pytest.approx(2.754491, abs=1e-5)
    assert (before.added, after.added) == pytest.approx((875.0, 825.0))
    # paid is the cost of the coins still held: three quarters of the second arrival
    assert portfolio.positions(book(estimated), "All").paid == pytest.approx(900.0)
    assert portfolio.positions(book(), "All").paid == pytest.approx(862.5)


def test_stocks_and_bitcoin_are_one_net_worth():
    held = book(stocks=True)
    out = portfolio.net_worth(held, "All")
    assert out.summary is not None
    assert by_day(out) == {
        dt.date(2026, 5, 31): 0.0,
        day(1): 1500.0,  # 1,000 of stocks, 500 of coins
        day(2): 1530.0,
        day(3): 2820.0,
        day(4): 2830.0,  # no Bitcoin price that day: the coins at their last value
        day(5): 1865.0,
        day(6): 1865.0,  # Saturday: the stocks at Friday's value
    }
    # day 1: 1500 / 1500; day 2: 1530 / 1500; day 3: 2820 / (1530 + 1150);
    # day 4: 2830 / 2820; day 5: (1865 + 825) / 2830
    growth = (1530 / 1500) * (2820 / 2680) * (2830 / 2820) * (2690 / 2830)
    assert out.summary.performance_pct == pytest.approx((growth - 1) * 100)
    assert out.summary.added == pytest.approx(1000 + 500 + 1150 - 825)


def test_the_positions_page_lists_bitcoin_by_its_kind():
    out = portfolio.positions(book(stocks=True), "All")
    assert out.net_worth == pytest.approx(1040.0 + 825.0)  # ten shares at $208, the coins
    rows = {row.isin: row for row in out.positions}
    coins = rows[BITCOIN_ID]
    assert (coins.name, coins.ticker, coins.kind) == ("Bitcoin", "BTC", Kind.BITCOIN)
    assert coins.value == pytest.approx(825.0)
    assert coins.share_pct == pytest.approx(825 / 1865 * 100)
    assert (coins.paid, coins.gain) == pytest.approx((862.5, -37.5))
    assert coins.gain_pct == pytest.approx(-37.5 / 862.5 * 100)
    # since the start the coins moved by their value now less what went in and out:
    # 825 - (500 + 1150 - 825)
    assert coins.moved == pytest.approx(0.0)
    assert coins.change_pct == pytest.approx(10.0)  # the price: 50,000 to 55,000

    def parts(split):
        return {part.label: (round(part.value, 6), part.members) for part in split}

    assert parts(out.by_kind) == {
        "Companies": (1040.0, ["Musterwerk"]),
        "Bitcoin": (825.0, ["Bitcoin"]),
    }
    # coins are no dollars, though their price is quoted in them
    assert parts(out.by_currency) == {
        "US dollar": (1040.0, ["Musterwerk"]),
        "Bitcoin": (825.0, ["Bitcoin"]),
    }
    for split in (out.by_sector, out.by_country, out.by_size):
        assert parts(split)["Not a company"] == (825.0, ["Bitcoin"])
    assert out.paid == pytest.approx(1000.0 + 862.5)
    assert out.no_price == []


def test_the_bitcoin_page():
    out = portfolio.position(book(), BITCOIN_ID, "All")
    assert out is not None
    assert (out.name, out.ticker, out.kind) == ("Bitcoin", "BTC", Kind.BITCOIN)
    assert [(line.symbol, line.where, line.shares) for line in out.lines] == [
        ("BTC", "Wallet", pytest.approx(0.015))
    ]
    assert out.shares == pytest.approx(0.015)
    assert out.value == pytest.approx(825.0)
    assert out.price == pytest.approx(55_000.0)
    assert out.paid == pytest.approx(862.5)
    assert out.average_buy_price == pytest.approx(57_500.0)
    assert out.gain == pytest.approx(-37.5)
    assert out.priced_from == COIN_PRICE
    assert [p.value for p in out.points] == pytest.approx([50_000, 52_000, 60_000, 55_000])

    # the coins still held came with the second arrival; the first was sent on
    (buy,) = out.buys
    assert (buy.day, buy.arrival, buy.typed_in) == (day(3), 2, True)
    assert buy.shares == pytest.approx(0.015)
    assert buy.cost == pytest.approx(862.5)
    assert buy.arrival_cost == pytest.approx(1150.0)  # what a correction replaces
    assert buy.price == pytest.approx(57_500.0)
    assert buy.worth == pytest.approx(825.0)
    assert buy.gain_pct == pytest.approx((55_000 / 57_500 - 1) * 100)


def test_an_arrival_nobody_corrected_is_marked_as_estimated():
    moves = [rules.CoinMove(ref=7, day=day(2), coins=0.01, worth=520.0)]
    out = portfolio.position(book(moves), BITCOIN_ID, "All")
    assert out is not None
    (buy,) = out.buys
    assert (buy.arrival, buy.typed_in, buy.cost, buy.arrival_cost) == (7, False, 520.0, 520.0)


def test_your_stack_is_amount_money_put_in_and_average_price_over_time():
    out = portfolio.position(book(), BITCOIN_ID, "All")
    assert out is not None
    amount, money, average = out.stack
    assert (amount.label, amount.unit) == ("Amount held", "btc")
    assert amount.value == pytest.approx(0.015)
    assert amount.change == pytest.approx(0.015)  # nothing was held three months ago
    # the ends of November to May, when nothing was held, then now
    assert amount.trend == pytest.approx([0, 0, 0, 0, 0, 0, 0, 0.015])
    assert (money.label, money.unit, money.value) == ("Money put in", "eur", pytest.approx(862.5))
    assert money.change == pytest.approx(862.5)
    assert money.trend[-1] == pytest.approx(862.5)
    assert (average.label, average.value) == ("Average buy price", pytest.approx(57_500.0))
    assert average.change is None  # there was no price paid three months ago
    assert average.trend == pytest.approx([57_500.0])


def test_the_stack_goes_back_month_by_month():
    # 0.01 at the end of March for 400, 0.01 in the middle of May for 600
    moves = [
        rules.CoinMove(ref=1, day=dt.date(2026, 3, 31), coins=0.01, worth=400.0),
        rules.CoinMove(ref=2, day=dt.date(2026, 5, 15), coins=0.01, worth=600.0),
    ]
    out = portfolio.position(book(moves), BITCOIN_ID, "All")
    assert out is not None
    amount, money, average = out.stack
    # November to February nothing; end of March and April 0.01; end of May and now 0.02
    assert amount.trend == pytest.approx([0, 0, 0, 0, 0.01, 0.01, 0.02, 0.02])
    assert money.trend == pytest.approx([0, 0, 0, 0, 400, 400, 1000, 1000])
    assert average.trend == pytest.approx([40_000, 40_000, 50_000, 50_000])
    # three months before 6 June is 8 March: nothing was held then
    assert (amount.change, money.change, average.change) == (
        pytest.approx(0.02),
        pytest.approx(1000.0),
        None,
    )


def test_coins_that_were_all_sent_on_are_no_position_but_stay_in_the_history():
    moves = [MOVES[0], rules.CoinMove(ref=9, day=day(2), coins=-0.01, worth=520.0)]
    held = book(moves)
    assert portfolio.position(held, BITCOIN_ID, "All") is None
    assert portfolio.positions(held, "All").positions == []
    out = portfolio.net_worth(held, "All")
    assert out.summary is not None
    assert out.summary.net_worth == 0.0
    assert out.summary.added == pytest.approx(-20.0)  # 500 in, 520 out
    assert out.summary.performance_pct == pytest.approx(4.0)  # 520 / 500


def test_without_a_bitcoin_price_the_coins_have_no_value_and_no_cost():
    out = Portfolio(now=NOW, tz=TZ)
    portfolio.hold_coins(out, [rules.CoinMove(ref=1, day=day(1), coins=0.01)])
    listed = portfolio.positions(out, "All")
    (row,) = listed.positions
    assert (row.value, row.paid, row.gain) == (None, None, None)
    assert listed.no_price == ["BTC on Wallet"]
    assert portfolio.net_worth(out, "All").available is False


def test_no_wallet_changes_nothing():
    out = Portfolio(now=NOW, tz=TZ)
    portfolio.hold_coins(out, [])
    assert (out.papers, out.lines, out.trades, out.coins) == ({}, [], [], [])
