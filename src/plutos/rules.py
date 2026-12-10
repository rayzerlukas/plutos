"""The rules behind every figure of step 1: "Definitions" in `docs/build-plan.md`.

Pure functions over plain values, so each rule can be checked against a hand calculation
(`tests/unit/test_plutos_rules.py`). All money is in euros unless a name says otherwise.

- **Performance** is computed day by day and chained. A day's return is

      (value at the end + euros received from sells + dividends)
      ---------------------------------------------------------  - 1
            (value the day before + euros spent on buys)

  so money that was added does not count as gain, and a dividend does. A buy counts from
  the start of its day, a sell until the end of its day.
- **Added by you** is the euros spent on buys minus the euros received from sells.
- **Paid** is the cost of the shares still held, first bought first sold, each buy at the
  exchange rate of its day and with its fees.
- **Bitcoin** (step 2) goes by the same rules. Coins that arrive in the wallet are a
  buy: at what the owner typed in as paid, and until then at what the coins were worth
  at that day's Bitcoin price. Coins sent out are a sale at what they were worth that
  day, and take the oldest coins first. Its value on a day is the coins held at the
  end of that day times that day's price.
- **The course of a day** (range "1D") is the close of the day before, then every price
  a fetch stored during the latest day that has any. Where the daily closes are newer
  than the stored prices, there is no course and "1D" is the last close against the one
  before it.
- **Inflation** (step 3), where an office publishes the price index only, is the index
  against the same month a year before. A month without one of the two has none.
- **A figure's quarter** (step 4). Companies report some figures as a sum since the
  start of their year (cash flows always, and the fourth quarter of everything, which
  only appears inside the full year). The single quarter is that sum less the sum up
  to the quarter before, both as the company reported them. A figure that is no sum
  (earnings per share, an average number of shares) is only taken where the company
  reported the quarter itself: nothing is estimated.
"""

import datetime as dt
import itertools
import math
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

Series = Sequence[tuple[dt.date, float]]
"""Values by day, oldest first."""

Moments = Sequence[tuple[dt.datetime, float]]
"""Values by the moment, oldest first."""

EPSILON = 1e-6


def at_or_before(series: Series, day: dt.date) -> float | None:
    """The value on `day`, or the last one before it."""
    i = bisect_right(series, day, key=lambda p: p[0])
    return series[i - 1][1] if i else None


def since(series: Series, day: dt.date) -> list[tuple[dt.date, float]]:
    """The part of a series from the last value on or before `day`."""
    i = bisect_right(series, day, key=lambda p: p[0])
    return list(series[max(i - 1, 0) :])


def course_of_day(
    moments: Moments, closes: Series, tz: dt.tzinfo
) -> list[tuple[dt.datetime, float]]:
    """The latest day that has stored prices: the close before that day, set at the start
    of the day, then the day's prices. Empty if that gives no line (fewer than two
    points) or if the daily closes are newer than the stored prices."""
    if not moments:
        return []
    day = moments[-1][0].astimezone(tz).date()
    if closes and closes[-1][0] > day:
        return []
    out = [(at, price) for at, price in moments if at.astimezone(tz).date() == day]
    before = at_or_before(closes, day - dt.timedelta(days=1))
    if before is not None:
        out.insert(0, (dt.datetime.combine(day, dt.time(), tzinfo=tz), before))
    return out if len(out) > 1 else []


def at_moment(moments: Moments, at: dt.datetime) -> float:
    """The price at a moment: the latest one stored at or before it, else the first."""
    found = bisect_right(moments, at, key=lambda m: m[0])
    return moments[max(found - 1, 0)][1]


def change_on_a_year(series: Series) -> list[tuple[dt.date, float]]:
    """A monthly series against the same month a year before, in percent. A month whose
    value a year before is missing has no change: nothing is filled in."""
    values = dict(series)
    out: list[tuple[dt.date, float]] = []
    for day, value in series:
        before = values.get(day.replace(year=day.year - 1)) if day.day == 1 else None
        if before is not None and before > 0:
            out.append((day, (value / before - 1) * 100))
    return out


def in_euros(series: Series, rates: Series | None) -> list[tuple[dt.date, float]]:
    """A price series in euros, each day at that day's rate. `rates=None`: already euros."""
    if rates is None:
        return list(series)
    out: list[tuple[dt.date, float]] = []
    for day, value in series:
        rate = at_or_before(rates, day)
        if rate is not None:
            out.append((day, value * rate))
    return out


# --- money in and out ---


@dataclass(frozen=True)
class Trade:
    """A share trade. `quantity` is positive for a buy, negative for a sell."""

    line: str
    """The line (one ISIN on one exchange) the trade belongs to."""
    day: dt.date
    quantity: float
    net_cash: float
    """What the trade moved in its currency, fees included: negative for a buy."""
    fx: float
    """Euros for one unit of the currency on the day of the trade."""
    ref: int | None = None
    """For coins that arrived in the wallet: the arrival, so its cost can be corrected."""

    @property
    def euros(self) -> float:
        """Euros spent (positive, for a buy) or received (negative, for a sell)."""
        return -self.net_cash * self.fx


@dataclass(frozen=True)
class Flow:
    """Money moved on one day."""

    bought: float = 0.0
    sold: float = 0.0
    dividends: float = 0.0
    """Dividends received, less the tax withheld."""

    @property
    def added(self) -> float:
        return self.bought - self.sold


def flows(
    trades: Iterable[Trade], dividends: Iterable[tuple[dt.date, float]]
) -> dict[dt.date, Flow]:
    """Per day: euros spent on buys, received from sells, and received as dividends."""
    bought: dict[dt.date, float] = defaultdict(float)
    sold: dict[dt.date, float] = defaultdict(float)
    paid_out: dict[dt.date, float] = defaultdict(float)
    for trade in trades:
        if trade.quantity > 0:
            bought[trade.day] += trade.euros
        else:
            sold[trade.day] -= trade.euros
    for day, euros in dividends:
        paid_out[day] += euros
    return {
        day: Flow(bought[day], sold[day], paid_out[day])
        for day in sorted({*bought, *sold, *paid_out})
    }


def on_value_days(by_day: Mapping[dt.date, Flow], days: Sequence[dt.date]) -> dict[dt.date, Flow]:
    """Move each day's flow to the first day that has a value (a weekend dividend counts
    on Monday). Flows after the last value day are left out: their value is not in yet."""
    out: dict[dt.date, Flow] = {}
    for day, flow in by_day.items():
        i = bisect_right(days, day)
        if i and days[i - 1] == day:
            target = day
        elif i < len(days):
            target = days[i]
        else:
            continue
        have = out.get(target, Flow())
        out[target] = Flow(
            have.bought + flow.bought, have.sold + flow.sold, have.dividends + flow.dividends
        )
    return out


# --- performance ---


NO_FLOW = Flow()


def day_return(before: float, after: float, flow: Flow = NO_FLOW) -> float:
    """One day's return with the money added that day taken out."""
    base = before + flow.bought
    if base <= EPSILON:
        return 0.0
    return (after + flow.sold + flow.dividends) / base - 1


def chain(values: Series, by_day: Mapping[dt.date, Flow]) -> list[float]:
    """Performance of each day since the first one, in percent. The first is 0."""
    out = [0.0]
    growth = 1.0
    for (_, before), (day, after) in itertools.pairwise(values):
        growth *= 1 + day_return(before, after, by_day.get(day, NO_FLOW))
        out.append((growth - 1) * 100)
    return out


def added(values: Series, by_day: Mapping[dt.date, Flow]) -> float:
    """Euros added by the owner after the first day of `values`, up to its last."""
    if not values:
        return 0.0
    first, last = values[0][0], values[-1][0]
    return sum(flow.added for day, flow in by_day.items() if first < day <= last)


def from_the_start(values: Series, by_day: Mapping[dt.date, Flow]) -> list[tuple[dt.date, float]]:
    """The whole history, beginning at zero: days before the first holding are dropped,
    and a zero is put before a first day that opens with a buy."""
    held = next((i for i, (_, value) in enumerate(values) if value > EPSILON), None)
    if held is None:
        return list(values[-1:])
    if held > 0:
        return list(values[held - 1 :])
    first = values[0][0]
    if by_day.get(first, NO_FLOW).bought > 0:
        return [(first - dt.timedelta(days=1), 0.0), *values]
    return list(values)


def growth_pct(series: Series) -> list[float]:
    """Each value against the first, in percent (for a price or the market yardstick)."""
    if not series or series[0][1] <= 0:
        return [0.0 for _ in series]
    start = series[0][1]
    return [(value / start - 1) * 100 for _, value in series]


# --- paid ---


@dataclass(frozen=True)
class Lot:
    """Shares of one buy that are still held."""

    day: dt.date
    shares: float
    cost: float
    """Euros paid for these shares, fees included, at the exchange rate of the buy."""
    ref: int | None = None
    """The trade's `ref`, where it has one."""

    @property
    def price(self) -> float:
        return self.cost / self.shares


def open_lots(trades: Iterable[Trade]) -> list[Lot]:
    """The buys still held on one line, oldest first: a sell takes the oldest shares."""
    lots: list[Lot] = []
    for trade in sorted(trades, key=lambda t: t.day):
        if trade.quantity > 0:
            lots.append(Lot(trade.day, trade.quantity, trade.euros, trade.ref))
            continue
        to_sell = -trade.quantity
        while to_sell > EPSILON and lots:
            lot = lots[0]
            if lot.shares <= to_sell + EPSILON:
                to_sell -= lot.shares
                lots.pop(0)
            else:
                keep = lot.shares - to_sell
                lots[0] = Lot(lot.day, keep, lot.cost * keep / lot.shares, lot.ref)
                to_sell = 0.0
    return lots


def explains(lots: Sequence[Lot], held: float) -> bool:
    """True if the buys add up to the shares held. If not (a buy older than the first
    report, a split), what was paid is not available."""
    return math.isclose(sum(lot.shares for lot in lots), held, abs_tol=1e-4)


def shares_on(trades: Iterable[Trade], held: float, day: dt.date) -> float:
    """Shares held at the end of `day`, counted back from the shares held now."""
    return held - sum(t.quantity for t in trades if t.day > day)


def moved(
    value_start: float, value_end: float, trades: Iterable[Trade], start: dt.date, end: dt.date
) -> float:
    """Euros a line gained from price moves after `start`: its change in value with the
    money put in or taken out left aside."""
    net = sum(t.euros for t in trades if start < t.day <= end)
    return value_end - value_start - net


# --- Bitcoin ---


@dataclass(frozen=True)
class CoinMove:
    """Coins that arrived in the wallet (`coins` above zero) or were sent out of it."""

    ref: int
    day: dt.date
    coins: float
    worth: float | None = None
    """Euros the coins were worth at that day's price, as stored when the day was over."""
    typed: float | None = None
    """Euros the owner typed in as paid for an arrival."""


def coin_worth(move: CoinMove, prices: Series) -> float | None:
    """What the coins of a move were worth on its day: the stored figure, and until
    there is one the latest price at or before the day. None without any price."""
    if move.worth is not None:
        return move.worth
    price = at_or_before(prices, move.day)
    return abs(move.coins) * price if price is not None else None


def coin_trades(line: str, moves: Iterable[CoinMove], prices: Series) -> list[Trade]:
    """The wallet's moves as trades in euros, so that paid, added by you and performance
    are computed for Bitcoin as for a share. An arrival is a buy at what was typed in,
    else at what the coins were worth that day; coins sent out are a sale at what they
    were worth that day. `prices` is Bitcoin's price in euros by day. A move that has
    no figure at all is left out: what was paid is then "Not available"."""
    out: list[Trade] = []
    for move in sorted(moves, key=lambda m: (m.day, m.ref)):
        euros = coin_worth(move, prices)
        if move.coins > 0 and move.typed is not None:
            euros = move.typed
        if euros is None:
            continue
        cash = -euros if move.coins > 0 else euros
        out.append(Trade(line, move.day, move.coins, cash, 1.0, move.ref))
    return out


def coin_days(
    moves: Iterable[CoinMove], prices: Series, today: dt.date
) -> list[tuple[dt.date, float]]:
    """Bitcoin's value by day, from the day of the first move: the coins held at the end
    of the day times that day's price. `today` gets a value even before it has a price
    of its own: the coins held now at the latest price."""
    ordered = sorted(moves, key=lambda m: m.day)
    if not ordered or not prices:
        return []
    out: list[tuple[dt.date, float]] = []
    held, done = 0.0, 0
    for day, price in prices:
        if day < ordered[0].day:
            continue
        while done < len(ordered) and ordered[done].day <= day:
            held += ordered[done].coins
            done += 1
        out.append((day, held * price))
    if today >= ordered[0].day and (not out or out[-1][0] < today):
        out.append((today, sum(move.coins for move in ordered) * prices[-1][1]))
    return out


def together_by_day(first: Series, second: Series) -> list[tuple[dt.date, float]]:
    """Two values by day added up, on every day one of them has a value. A day one of
    them has none for goes by its last value before (shares have no value at the
    weekend, Bitcoin has one every day), and by zero before its first."""
    if not first or not second:
        return list(first or second)
    days = sorted({day for day, _ in first} | {day for day, _ in second})
    return [
        (day, (at_or_before(first, day) or 0.0) + (at_or_before(second, day) or 0.0))
        for day in days
    ]


# --- how positions relate ---


def equal_positions(values: Sequence[float]) -> float | None:
    """How many equal positions would be as concentrated as these (1 / sum of squared shares)."""
    total = sum(values)
    if total <= 0:
        return None
    return 1 / sum((v / total) ** 2 for v in values)


MIN_COMMON_DAYS = 60


def together(a: Series, b: Series) -> float | None:
    """How much two prices move together: the correlation of their daily changes on the
    days both have. None with fewer than `MIN_COMMON_DAYS` such days."""
    other = dict(b)
    common = [(value, other[day]) for day, value in a if day in other]
    moves = [
        (x1 / x0 - 1, y1 / y0 - 1)
        for (x0, y0), (x1, y1) in itertools.pairwise(common)
        if x0 > 0 and y0 > 0
    ]
    if len(moves) < MIN_COMMON_DAYS:
        return None
    n = len(moves)
    mean_x = sum(x for x, _ in moves) / n
    mean_y = sum(y for _, y in moves) / n
    cov = sum((x - mean_x) * (y - mean_y) for x, y in moves)
    var_x = sum((x - mean_x) ** 2 for x, _ in moves)
    var_y = sum((y - mean_y) ** 2 for _, y in moves)
    if var_x <= 0 or var_y <= 0:
        return None
    return cov / math.sqrt(var_x * var_y)


# --- step 4: a figure's quarter ---

QUARTER_DAYS = (80, 100)
"""How long a quarter is, in days: thirteen weeks or three months, and a fourteenth week
in some years."""


@dataclass(frozen=True)
class Reported:
    """A value a company reported for a period, first and last day included."""

    start: dt.date
    end: dt.date
    value: Decimal
    filed: dt.date


@dataclass(frozen=True)
class Quarter:
    start: dt.date
    end: dt.date
    value: Decimal
    filed: dt.date
    subtracted: bool = False
    """True where the value is a sum since the start of the year less the sum before."""


def _is_quarter(days: int) -> bool:
    return QUARTER_DAYS[0] <= days <= QUARTER_DAYS[1]


def single_quarters(reported: Iterable[Reported], *, sums: bool) -> list[Quarter]:
    """The single quarters in what a company reported for one figure, oldest first.

    A period reported more than once counts as it was filed last. With `sums`, a quarter
    the company did not report by itself is a longer period less the period with the
    same first day that ends a quarter earlier."""
    latest: dict[tuple[dt.date, dt.date], Reported] = {}
    for fact in reported:
        have = latest.get((fact.start, fact.end))
        if have is None or fact.filed >= have.filed:
            latest[(fact.start, fact.end)] = fact
    quarters: dict[dt.date, Quarter] = {}
    for fact in latest.values():
        have = quarters.get(fact.end)
        if _is_quarter((fact.end - fact.start).days + 1) and (
            have is None or fact.filed >= have.filed
        ):
            quarters[fact.end] = Quarter(fact.start, fact.end, fact.value, fact.filed)
    if sums:
        for fact in latest.values():
            if fact.end in quarters or (fact.end - fact.start).days + 1 <= QUARTER_DAYS[1]:
                continue
            before = [
                other
                for (start, end), other in latest.items()
                if start == fact.start and _is_quarter((fact.end - end).days)
            ]
            if before:
                part = max(before, key=lambda other: other.end)
                quarters[fact.end] = Quarter(
                    part.end + dt.timedelta(days=1),
                    fact.end,
                    fact.value - part.value,
                    max(fact.filed, part.filed),
                    subtracted=True,
                )
    return sorted(quarters.values(), key=lambda q: q.end)
