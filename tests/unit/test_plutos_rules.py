"""The rules of step 1 against hand calculations ("Definitions" in docs/build-plan.md)."""

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from plutos import rules
from plutos.rules import Flow, Lot, Reported, Trade


def day(n: int) -> dt.date:
    return dt.date(2026, 6, n)


def buy(n: int, shares: float, cash: float, fx: float = 1.0, line: str = "A") -> Trade:
    return Trade(line, day(n), shares, -cash, fx)


def sell(n: int, shares: float, cash: float, fx: float = 1.0, line: str = "A") -> Trade:
    return Trade(line, day(n), -shares, cash, fx)


# The worked example. Stock value at the end of each day, and what happened that day:
#   day 1: buy for 1,000             value 1,000   1000 / (0 + 1000)            =  0 %
#   day 2:                           value 1,100   1100 / 1000                  = +10 %
#   day 3: buy for 500               value 1,650   1650 / (1100 + 500)          = +3.125 %
#   day 4: sell, 330 received        value 1,300   (1300 + 330) / 1650          = -1.2121 %
#   day 5: dividend 20, tax 3.70     value 1,300   (1300 + 16.30) / 1300        = +1.2538 %
# Chained: 1.1 x 1.03125 x (1630 / 1650) x (1316.3 / 1300) = 1.134676 -> +13.4676 %
VALUES = [(day(1), 1000.0), (day(2), 1100.0), (day(3), 1650.0), (day(4), 1300.0), (day(5), 1300.0)]
TRADES = [buy(1, 10, 1000), buy(3, 4, 500), sell(4, 3, 330)]
DIVIDENDS = [(day(5), 20.0), (day(5), -3.70)]


def test_flows_per_day_in_euros():
    by_day = rules.flows(TRADES, DIVIDENDS)
    assert by_day[day(1)] == Flow(bought=1000)
    assert by_day[day(3)] == Flow(bought=500)
    assert by_day[day(4)] == Flow(sold=330)
    assert by_day[day(5)].dividends == pytest.approx(16.30)
    assert day(2) not in by_day


def test_a_trade_in_dollars_counts_at_the_rate_of_its_day():
    # 10 shares at $100 plus $1 fee, at 0.90 euros a dollar: 1,001 x 0.90 = 900.90 euros
    assert buy(1, 10, 1001, fx=0.90).euros == pytest.approx(900.90)
    # a sell that brings in $499 at 0.95: 474.05 euros received
    assert sell(2, 4, 499, fx=0.95).euros == pytest.approx(-474.05)


def test_performance_matches_the_hand_calculation():
    by_day = rules.flows(TRADES, DIVIDENDS)
    history = rules.from_the_start(VALUES, by_day)
    assert history[0] == (dt.date(2026, 5, 31), 0.0)  # the account starts at zero
    performance = rules.chain(history, by_day)
    assert performance == pytest.approx([0, 0, 10, 13.4375, 12.0625, 13.467591], abs=1e-5)


def test_buying_is_not_a_gain_and_selling_is_not_a_loss():
    # nothing moves in price: 1,000 in, 500 more in, 400 out
    values = [(day(1), 1000.0), (day(2), 1500.0), (day(3), 1100.0)]
    by_day = rules.flows([buy(1, 10, 1000), buy(2, 5, 500), sell(3, 4, 400)], [])
    assert rules.chain(rules.from_the_start(values, by_day), by_day) == pytest.approx([0, 0, 0, 0])


def test_change_is_added_by_you_plus_what_prices_did():
    by_day = rules.flows(TRADES, DIVIDENDS)
    history = rules.from_the_start(VALUES, by_day)
    change = history[-1][1] - history[0][1]
    added = rules.added(history, by_day)
    assert change == 1300
    assert added == 1000 + 500 - 330  # 1,170 euros added by you
    assert change - added == 130  # from prices
    # within a range only the days after its first day count
    assert rules.added(VALUES[2:], by_day) == -330


def test_a_range_measures_from_its_first_day():
    by_day = rules.flows(TRADES, DIVIDENDS)
    # from day 3 to day 5: (1630 / 1650) x (1316.3 / 1300) - 1 = +0.02653 %
    assert rules.chain(VALUES[2:], by_day)[-1] == pytest.approx(0.026527, abs=1e-5)


def test_history_drops_the_days_before_the_first_holding():
    values = [(day(1), 0.0), (day(2), 0.0), (day(3), 500.0), (day(4), 550.0)]
    by_day = rules.flows([buy(3, 5, 500)], [])
    history = rules.from_the_start(values, by_day)
    assert history == values[1:]
    assert rules.chain(history, by_day) == pytest.approx([0, 0, 10])


def test_history_that_opens_with_shares_of_unknown_cost_starts_at_its_first_day():
    # the report begins after the first buy: nothing is known about day 0
    values = [(day(1), 800.0), (day(2), 880.0)]
    assert rules.from_the_start(values, {}) == values
    assert rules.chain(values, {}) == pytest.approx([0, 10])


def test_money_on_a_day_without_a_value_counts_on_the_next_one():
    days = [day(5), day(8)]  # Friday and Monday
    by_day = {day(6): Flow(dividends=12.0), day(8): Flow(bought=100.0), day(9): Flow(sold=5.0)}
    moved = rules.on_value_days(by_day, days)
    assert moved == {day(8): Flow(bought=100.0, dividends=12.0)}  # day 9 has no value yet


def test_a_day_with_nothing_held_and_nothing_bought_returns_zero():
    assert rules.day_return(0, 0) == 0
    assert rules.day_return(0, 120, Flow(bought=100)) == pytest.approx(0.2)


# Paid, first bought first sold:
#   buy 10 at $100 + $1 fee at 0.90 -> 900.90 euros
#   buy  5 at $120 + $1 fee at 0.95 -> 570.95 euros
#   sell 4                          -> 6 of the first buy are left: 900.90 x 6/10 = 540.54
# Paid for the 11 shares held: 540.54 + 570.95 = 1,111.49 euros
PAID_TRADES = [
    buy(1, 10, 1001, fx=0.90),
    buy(2, 5, 601, fx=0.95),
    sell(3, 4, 499, fx=0.93),
]


def test_paid_is_the_cost_of_the_shares_still_held():
    lots = rules.open_lots(PAID_TRADES)
    assert [(lot.day, lot.shares) for lot in lots] == [(day(1), 6), (day(2), 5)]
    assert lots[0].cost == pytest.approx(540.54)
    assert lots[1].cost == pytest.approx(570.95)
    assert sum(lot.cost for lot in lots) == pytest.approx(1111.49)
    assert lots[0].price == pytest.approx(90.09)  # euros a share, fee included
    assert rules.explains(lots, 11)


def test_a_sell_can_use_up_whole_buys():
    lots = rules.open_lots([buy(1, 3, 300), buy(2, 3, 330), sell(3, 4, 480), buy(4, 1, 130)])
    assert lots == [Lot(day(2), 2, pytest.approx(220.0)), Lot(day(4), 1, 130)]


def test_paid_is_not_available_when_the_buys_do_not_add_up():
    lots = rules.open_lots([buy(1, 10, 1000)])
    assert not rules.explains(lots, 25)  # 15 shares came from before the first report
    assert rules.explains([], 0)


def test_shares_held_on_an_earlier_day():
    assert rules.shares_on(PAID_TRADES, 11, day(1)) == 10
    assert rules.shares_on(PAID_TRADES, 11, day(2)) == 15
    assert rules.shares_on(PAID_TRADES, 11, day(3)) == 11
    assert rules.shares_on(PAID_TRADES, 11, dt.date(2026, 5, 1)) == 0


def test_what_moved_a_line_leaves_money_put_in_aside():
    # worth 1,000 at the start, 1,650 at the end, 500 bought in between: prices added 150
    trades = [buy(1, 10, 1000), buy(3, 4, 500)]
    assert rules.moved(1000, 1650, trades, day(1), day(5)) == 150
    # sold for 330 and worth 1,300 after being worth 1,650: prices took 20
    assert rules.moved(1650, 1300, [sell(4, 3, 330)], day(3), day(5)) == -20


def test_prices_in_euros_use_the_rate_of_each_day():
    closes = [(day(1), 100.0), (day(2), 110.0), (day(3), 120.0)]
    rates = [(day(1), 0.90), (day(3), 0.80)]  # day 2 has no rate of its own
    euros = rules.in_euros(closes, rates)
    assert [d for d, _ in euros] == [day(1), day(2), day(3)]
    assert [v for _, v in euros] == pytest.approx([90.0, 99.0, 96.0])
    assert rules.in_euros(closes, None) == closes
    assert rules.in_euros(closes, [(day(2), 0.5)]) == [(day(2), 55.0), (day(3), 60.0)]


def test_series_lookups():
    series = [(day(1), 1.0), (day(3), 3.0), (day(5), 5.0)]
    assert rules.at_or_before(series, day(4)) == 3.0
    assert rules.at_or_before(series, day(1)) == 1.0
    assert rules.at_or_before(series, dt.date(2026, 5, 1)) is None
    assert rules.since(series, day(4)) == [(day(3), 3.0), (day(5), 5.0)]
    assert rules.since(series, dt.date(2026, 5, 1)) == series
    assert rules.growth_pct(series) == pytest.approx([0, 200, 400])


def test_spread_like_equal_positions():
    assert rules.equal_positions([100, 100, 100, 100]) == pytest.approx(4)
    # 50 %, 30 %, 20 %: 1 / (0.25 + 0.09 + 0.04) = 2.63
    assert rules.equal_positions([50, 30, 20]) == pytest.approx(2.6316, abs=1e-4)
    assert rules.equal_positions([]) is None


def _prices(moves: list[float]) -> list[tuple[dt.date, float]]:
    out, price = [], 100.0
    for i, move in enumerate(moves):
        price *= 1 + move
        out.append((dt.date(2026, 1, 1) + dt.timedelta(days=i), price))
    return out


def test_what_moves_together():
    up_down = [0.01 if i % 2 else -0.01 for i in range(80)]
    same = _prices(up_down)
    double = _prices([2 * m for m in up_down])
    opposite = _prices([-m for m in up_down])
    assert rules.together(same, double) == pytest.approx(1.0)
    assert rules.together(same, opposite) == pytest.approx(-1.0)
    assert rules.together(same, same[:30]) is None  # too few days in common
    flat = [(d, 50.0) for d, _ in same]
    assert rules.together(same, flat) is None  # a price that never moves


def test_inflation_is_the_index_against_the_same_month_a_year_before():
    def month(year: int, number: int) -> dt.date:
        return dt.date(year, number, 1)

    index = [
        (month(2025, 1), 200.0),
        (month(2025, 2), 201.0),
        # March 2025 was not published
        (month(2026, 1), 206.0),  # 206 / 200 = +3 %
        (month(2026, 2), 205.02),  # 205.02 / 201 = +2 %
        (month(2026, 3), 207.0),  # nothing to compare with
    ]
    change = rules.change_on_a_year(index)
    assert [day for day, _ in change] == [month(2026, 1), month(2026, 2)]
    assert [value for _, value in change] == pytest.approx([3.0, 2.0])
    assert rules.change_on_a_year([]) == []


# --- step 4: a figure's quarter ---


def reported(start: str, end: str, value: int, filed: str = "2026-11-01") -> Reported:
    return Reported(
        dt.date.fromisoformat(start),
        dt.date.fromisoformat(end),
        Decimal(value),
        dt.date.fromisoformat(filed),
    )


def test_a_sum_since_the_start_of_the_year_becomes_single_quarters():
    # Cash from operations as a company reports it: 3, 6 and 9 months and the full year.
    #   first quarter:  reported itself          =  9
    #   second quarter: 19 - 9                   = 10
    #   third quarter:  30 - 19                  = 11
    #   fourth quarter: 42 - 30                  = 12
    cash = [
        reported("2025-01-01", "2025-03-31", 9, "2025-05-01"),
        reported("2025-01-01", "2025-06-30", 19, "2025-08-01"),
        reported("2025-01-01", "2025-09-30", 30, "2025-11-01"),
        reported("2025-01-01", "2025-12-31", 42, "2026-02-01"),
    ]
    quarters = rules.single_quarters(cash, sums=True)
    assert [(q.start, q.end, q.value, q.subtracted) for q in quarters] == [
        (dt.date(2025, 1, 1), dt.date(2025, 3, 31), 9, False),
        (dt.date(2025, 4, 1), dt.date(2025, 6, 30), 10, True),
        (dt.date(2025, 7, 1), dt.date(2025, 9, 30), 11, True),
        (dt.date(2025, 10, 1), dt.date(2025, 12, 31), 12, True),
    ]
    # a subtracted quarter is as new as the later of its two filings
    assert [q.filed.isoformat() for q in quarters][1:] == ["2025-08-01", "2025-11-01", "2026-02-01"]


def test_a_quarter_the_company_reported_itself_is_taken_as_it_is():
    # revenue: the quarter itself and the sum to date, which would give the same 11
    revenue = [
        reported("2025-07-01", "2025-09-30", 11),
        reported("2025-01-01", "2025-06-30", 19),
        reported("2025-01-01", "2025-09-30", 30),
    ]
    [third] = [q for q in rules.single_quarters(revenue, sums=True) if q.end.month == 9]
    assert (third.value, third.subtracted) == (11, False)


def test_a_sum_without_the_sum_before_gives_no_quarter():
    # nine months, but nothing for the first six: the third quarter cannot be worked out
    only = [reported("2025-01-01", "2025-09-30", 30)]
    assert rules.single_quarters(only, sums=True) == []
    # the full year less nine months of another year is nothing either
    mixed = [reported("2025-01-01", "2025-12-31", 42), reported("2024-01-01", "2024-09-30", 25)]
    assert rules.single_quarters(mixed, sums=True) == []


def test_a_figure_that_is_no_sum_is_never_subtracted():
    # earnings per share: 0.40 + 0.44 + 0.48 and 1.84 for the year. The fourth quarter is
    # not 1.84 - 1.32, because the number of shares differs from quarter to quarter.
    per_share = [
        reported("2025-01-01", "2025-03-31", 40),
        reported("2025-04-01", "2025-06-30", 44),
        reported("2025-07-01", "2025-09-30", 48),
        reported("2025-01-01", "2025-09-30", 132),
        reported("2025-01-01", "2025-12-31", 184),
    ]
    quarters = rules.single_quarters(per_share, sums=False)
    assert [q.value for q in quarters] == [40, 44, 48]


def test_a_period_reported_again_counts_as_filed_last():
    twice = [
        reported("2025-04-01", "2025-06-30", 2650, "2025-08-01"),
        reported("2025-04-01", "2025-06-30", 2700, "2026-08-01"),  # restated a year later
    ]
    [quarter] = rules.single_quarters(twice, sums=True)
    assert (quarter.value, quarter.filed) == (2700, dt.date(2026, 8, 1))


def test_quarters_of_thirteen_and_fourteen_weeks_count_and_longer_periods_do_not():
    weeks = [
        reported("2026-04-27", "2026-07-26", 1),  # 13 weeks
        reported("2025-10-27", "2026-02-01", 2),  # 14 weeks
        reported("2026-01-26", "2026-07-26", 3),  # half a year
        reported("2026-07-01", "2026-07-31", 4),  # a month
    ]
    assert [q.value for q in rules.single_quarters(weeks, sums=False)] == [2, 1]


# --- the course of a day (range "1D") ---

BERLIN = ZoneInfo("Europe/Berlin")


def at(n: int, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime(2026, 6, n, hour, minute, tzinfo=BERLIN)


def test_the_course_of_a_day_is_the_close_before_and_then_every_price_stored_that_day():
    closes = [(day(3), 98.0), (day(4), 100.0)]
    stored = [
        (at(4, 21, 45), 100.0),  # the evening before
        (at(5, 15, 45), 101.0),
        (at(5, 16, 0), 103.0),
        (at(5, 16, 15), 102.0),
    ]
    course = rules.course_of_day(stored, closes, BERLIN)
    assert course == [
        (at(5, 0), 100.0),  # the close of 4 June, at the start of the day
        (at(5, 15, 45), 101.0),
        (at(5, 16, 0), 103.0),
        (at(5, 16, 15), 102.0),
    ]
    # the day's change is against the close before: 102 / 100 = +2 %
    assert course[-1][1] / course[0][1] - 1 == pytest.approx(0.02)
    # in the evening the day's own close is stored too: the course stays as it is
    assert rules.course_of_day(stored, [*closes, (day(5), 102.0)], BERLIN) == course


def test_a_day_is_a_day_in_the_apps_time_zone():
    # 23:30 in New York on 4 June is 05:30 on 5 June in Berlin
    late = dt.datetime(2026, 6, 4, 23, 30, tzinfo=ZoneInfo("America/New_York"))
    course = rules.course_of_day([(at(4, 21), 100.0), (late, 101.0)], [(day(4), 100.0)], BERLIN)
    assert course == [(at(5, 0), 100.0), (late, 101.0)]


def test_there_is_no_course_without_a_line_or_when_the_closes_are_newer():
    closes = [(day(3), 98.0), (day(4), 100.0)]
    assert rules.course_of_day([], closes, BERLIN) == []
    # one price and no close before it: a single point is no line
    assert rules.course_of_day([(at(5, 16), 101.0)], [], BERLIN) == []
    # no price was stored since 2 June, but closes came in up to 4 June
    assert rules.course_of_day([(at(2, 16), 97.0), (at(2, 17), 97.5)], closes, BERLIN) == []


def test_the_price_at_a_moment_is_the_latest_one_stored_by_then():
    course = [(at(5, 0), 100.0), (at(5, 15, 45), 101.0), (at(5, 16, 15), 102.0)]
    assert rules.at_moment(course, at(5, 9)) == 100.0
    assert rules.at_moment(course, at(5, 15, 45)) == 101.0
    assert rules.at_moment(course, at(5, 16)) == 101.0
    assert rules.at_moment(course, at(5, 22)) == 102.0
    assert rules.at_moment(course, at(4, 22)) == 100.0  # before the first: the first


# --- Bitcoin ---

# The worked example. Bitcoin's price in euros and what the wallet did:
#   day 1: 50,000   0.01 arrives, worth 500
#   day 2: 52,000
#   day 3: 60,000   0.02 arrives, worth 1,200; the owner types in 1,150 as paid
#   day 4: no price
#   day 5: 55,000   0.015 is sent out, worth 825
COIN_PRICES = [(day(1), 50_000.0), (day(2), 52_000.0), (day(3), 60_000.0), (day(5), 55_000.0)]
ARRIVAL = rules.CoinMove(ref=1, day=day(1), coins=0.01, worth=500.0)
CORRECTED = rules.CoinMove(ref=2, day=day(3), coins=0.02, worth=1200.0, typed=1150.0)
SENT = rules.CoinMove(ref=3, day=day(5), coins=-0.015, worth=825.0)
COINS = [ARRIVAL, CORRECTED, SENT]


def test_coins_that_arrive_are_a_buy_and_coins_sent_out_a_sale():
    trades = rules.coin_trades("BTC", COINS, COIN_PRICES)
    assert trades == [
        Trade("BTC", day(1), 0.01, -500.0, 1.0, ref=1),  # at what they were worth that day
        Trade("BTC", day(3), 0.02, -1150.0, 1.0, ref=2),  # at what the owner typed in
        Trade("BTC", day(5), -0.015, 825.0, 1.0, ref=3),  # a sale at that day's price
    ]
    by_day = rules.flows(trades, [])
    assert by_day == {
        day(1): Flow(bought=500),
        day(3): Flow(bought=1150),
        day(5): Flow(sold=825),
    }


def test_coins_sent_out_take_the_oldest_coins_first():
    lots = rules.open_lots(rules.coin_trades("BTC", COINS, COIN_PRICES))
    # 0.015 sent: all 0.01 of the first arrival and 0.005 of the second.
    # 0.015 of the second are left, at three quarters of its 1,150: 862.50
    assert len(lots) == 1
    assert (lots[0].day, lots[0].ref) == (day(3), 2)
    assert lots[0].shares == pytest.approx(0.015)
    assert lots[0].cost == pytest.approx(862.50)
    assert lots[0].price == pytest.approx(57_500)


def test_until_the_owner_types_in_a_cost_it_is_what_the_coins_were_worth_that_day():
    estimated = rules.CoinMove(ref=2, day=day(3), coins=0.02, worth=1200.0)
    trades = rules.coin_trades("BTC", [ARRIVAL, estimated, SENT], COIN_PRICES)
    assert trades[1].euros == 1200.0
    lots = rules.open_lots(trades)
    assert lots[0].cost == pytest.approx(900.0)  # three quarters of 1,200


def test_a_move_without_a_stored_figure_goes_by_the_latest_price_before_it():
    # day 4 has no price: 0.01 at day 3's 60,000 is 600
    fresh = rules.CoinMove(ref=4, day=day(4), coins=0.01)
    assert rules.coin_worth(fresh, COIN_PRICES) == pytest.approx(600.0)
    (trade,) = rules.coin_trades("BTC", [fresh], COIN_PRICES)
    assert trade.euros == pytest.approx(600.0)
    # a typed-in cost needs no price at all; a move with neither is left out
    typed = rules.CoinMove(ref=5, day=day(4), coins=0.01, typed=590.0)
    assert [t.euros for t in rules.coin_trades("BTC", [typed, fresh], [])] == [590.0]


def test_bitcoins_value_on_a_day_is_the_coins_held_that_day_at_that_days_price():
    values = rules.coin_days(COINS, COIN_PRICES, day(6))
    assert [d for d, _ in values] == [day(1), day(2), day(3), day(5), day(6)]
    assert [value for _, value in values] == pytest.approx(
        [
            500.0,  # 0.01 x 50,000
            520.0,  # 0.01 x 52,000
            1800.0,  # 0.03 x 60,000
            825.0,  # 0.015 x 55,000
            825.0,  # today has no price yet: the coins held now at the latest
        ]
    )
    # a day that has its own price is not added a second time
    assert len(rules.coin_days(COINS, COIN_PRICES, day(5))) == 4
    # nothing without a price, and nothing without coins
    assert rules.coin_days(COINS, [], day(6)) == []
    assert rules.coin_days([], COIN_PRICES, day(6)) == []


def test_bitcoins_performance_counts_an_arrival_as_money_added_at_its_cost():
    trades = rules.coin_trades("BTC", COINS, COIN_PRICES)
    by_day = rules.flows(trades, [])
    values = rules.coin_days(COINS, COIN_PRICES, day(6))
    history = rules.from_the_start(values, rules.on_value_days(by_day, [d for d, _ in values]))
    #   day 1: 500 / (0 + 500)                 =  0 %
    #   day 2: 520 / 500                       = +4 %
    #   day 3: 1800 / (520 + 1150)             = +7.7844 %
    #   day 5: (825 + 825) / 1800              = -8.3333 %
    #   day 6: 825 / 825                       =  0 %
    # Chained: 1.04 x (1800 / 1670) x (1650 / 1800) = 1.027545 -> +2.7545 %
    assert rules.chain(history, by_day) == pytest.approx(
        [0, 0, 4, 12.095808, 2.754491, 2.754491], abs=1e-5
    )
    assert rules.added(history, by_day) == pytest.approx(825.0)  # 500 + 1150 - 825
    # with the estimate of 1,200 in place of the typed-in 1,150, day 3 is 1800 / 1720:
    # 1.04 x (1800 / 1720) x (1650 / 1800) = 0.997674 -> -0.2326 %
    estimated = rules.CoinMove(ref=2, day=day(3), coins=0.02, worth=1200.0)
    by_day = rules.flows(rules.coin_trades("BTC", [ARRIVAL, estimated, SENT], COIN_PRICES), [])
    assert rules.chain(history, by_day)[-1] == pytest.approx(-0.232558, abs=1e-5)


def test_stocks_and_coins_are_added_up_on_every_day_either_has_a_value():
    stocks = [(day(1), 100.0), (day(2), 110.0), (day(5), 120.0)]  # no value at the weekend
    coins = [(day(2), 10.0), (day(3), 12.0), (day(4), 13.0), (day(5), 11.0)]
    assert rules.together_by_day(stocks, coins) == [
        (day(1), 100.0),  # no coins yet
        (day(2), 120.0),
        (day(3), 122.0),  # the stocks at their last value
        (day(4), 123.0),
        (day(5), 131.0),
    ]
    assert rules.together_by_day(stocks, []) == stocks
    assert rules.together_by_day([], coins) == coins
