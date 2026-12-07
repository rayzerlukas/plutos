"""Demo mode: a fixed sample data set behind the same API.

The values are the mockup's (`design/mockup/Main.dc.html`, `System.dc.html`,
`Settings.dc.html`): the same seeded random walks, ported from its JavaScript, and the
same sample runs, renamed to the jobs of the build plan. Everything is invented; the
demo clock stands still at `NOW`.
"""

import datetime as dt
import math
from decimal import Decimal
from functools import cache
from zoneinfo import ZoneInfo

from plutos import jobs
from plutos.db.models import Run, RunStatus
from plutos.networth import NetWorthOut, NetWorthPoint, NetWorthSummary, Range
from plutos.secrets import FIELDS, SecretStatus

TZ = ZoneInfo("Europe/Berlin")
NOW = dt.datetime(2026, 12, 6, 22, 6, tzinfo=TZ)
TODAY = NOW.date()

_M = 2147483647
_DAYS = 2200
_SPANS: dict[Range, int] = {
    "1D": 1,
    "1W": 7,
    "1M": 30,
    "3M": 90,
    "6M": 180,
    "1Y": 365,
    "5Y": 1826,
    "All": _DAYS,
}


def _js_round(x: float) -> int:
    return math.floor(x + 0.5)


# --- net worth (Main.dc.html) ---


@cache
def _walk() -> tuple[list[float], list[float], float]:
    """Daily net worth ending at 24,000 euros, the daily returns, and euros added per day."""
    seed, value = 11, 1500.0
    worth: list[float] = []
    returns: list[float] = []
    for _ in range(_DAYS):
        seed = (seed * 16807) % _M
        a = seed / _M - 0.48
        seed = (seed * 16807) % _M  # the mockup draws a second number for the market line
        r = a * 0.024
        value = value * (1 + r) + 9
        worth.append(value)
        returns.append(r)
    k = 24000 / worth[-1]
    return [x * k for x in worth], returns, 9 * k


def _bridge(seed: int, points: int, start: float, end: float, amp: float) -> list[float]:
    """A random path from `start` to `end`, for the ranges within a week."""
    walk = [0.0]
    for _ in range(1, points):
        seed = (seed * 16807) % _M
        walk.append(walk[-1] + (seed / _M - 0.5))
    last = walk[-1]
    return [
        start + (end - start) * (i / (points - 1)) + (x - last * (i / (points - 1))) * amp
        for i, x in enumerate(walk)
    ]


def net_worth(range_: Range) -> NetWorthOut:
    worth, returns, per_day = _walk()
    n = _SPANS[range_]
    last = worth[-1]
    midnight = dt.datetime.combine(TODAY, dt.time(), tzinfo=TZ)

    if range_ in ("1D", "1W"):
        start = worth[_DAYS - 1 - n]
        if range_ == "1D":
            values = _bridge(5, 85, start, last, 40)
            m = len(values)
            times = [
                midnight + dt.timedelta(minutes=480 + _js_round(i / (m - 1) * 168) * 5)
                for i in range(m)
            ]
        else:
            values = _bridge(9, 120, start, last, 60)
            m = len(values)
            times = [
                midnight + dt.timedelta(hours=22 - _js_round((m - 1 - i) / (m - 1) * 168))
                for i in range(m)
            ]
        points = [
            NetWorthPoint(t=t, value=v, performance_pct=(v / values[0] - 1) * 100)
            for t, v in zip(times, values, strict=True)
        ]
        summary = NetWorthSummary(
            net_worth=last,
            change=last - start,
            performance_pct=(last - start) / start * 100,
            added=None,
        )
        return NetWorthOut(
            range=range_, available=True, intraday=True, summary=summary, points=points
        )

    first = _DAYS - n
    every = math.ceil(n / 240)
    index = list(range(0, n, every))
    if index[-1] != n - 1:
        index.append(n - 1)
    # performance: daily returns chained, so money added does not count
    chained = 1.0
    performance: list[float] = []
    for j in range(n):
        chained *= 1 + returns[first + j]
        performance.append((chained - 1) * 100)
    points = [
        NetWorthPoint(
            t=midnight - dt.timedelta(days=n - 1 - i),
            value=worth[first + i],
            performance_pct=performance[i],
        )
        for i in index
    ]
    summary = NetWorthSummary(
        net_worth=last,
        change=last - worth[first],
        performance_pct=performance[-1],
        added=per_day * n,
    )
    return NetWorthOut(range=range_, available=True, intraday=False, summary=summary, points=points)


# --- runs (System.dc.html) ---


def _money(x: float) -> Decimal:
    return Decimal(f"{x:.4f}")


@cache
def _costs() -> dict[int, tuple[Decimal, Decimal, Decimal]]:
    """Per day back from today: the mockup's cost of the morning run, the news scans and
    an earnings read."""
    seed = 37
    reads = {25: 0.88, 23: 0.79, 16: 0.93, 3: 0.84}
    out: dict[int, tuple[Decimal, Decimal, Decimal]] = {}
    for back in range(29, -1, -1):
        seed = (seed * 16807) % _M
        morning = 0.16 + seed / _M * 0.1
        seed = (seed * 16807) % _M
        news = 0.14 + seed / _M * 0.12
        out[back] = (_money(morning), _money(news), _money(reads.get(back, 0.0)))
    return out


@cache
def runs() -> tuple[Run, ...]:
    """Sample runs of the last 14 days, oldest first."""
    out: list[Run] = []

    def add(
        back: int,
        time: str,
        job: str,
        source: str | None,
        seconds: float,
        result: str,
        *,
        status: RunStatus = RunStatus.OK,
        detail: str | None = None,
        requests: int = 0,
        model: str | None = None,
        cost: Decimal | None = None,
    ) -> None:
        hour, minute = (int(x) for x in time.split(":"))
        started = dt.datetime.combine(
            TODAY - dt.timedelta(days=back), dt.time(hour, minute), tzinfo=TZ
        )
        if started > NOW:
            return
        failed = status is RunStatus.FAILED
        out.append(
            Run(
                id=len(out) + 1,
                job=job,
                source=source,
                detail=detail,
                status=status,
                queued_at=started,
                started_at=started,
                finished_at=started + dt.timedelta(seconds=seconds),
                result=None if failed else result,
                error=result if failed else None,
                model=model,
                usage={"requests": requests} if requests else {},
                cost_usd=cost,
            )
        )

    warn, fail = RunStatus.WARNING, RunStatus.FAILED
    for back in range(13, -1, -1):
        morning, news, read = _costs()[back]
        add(back, "03:00", "backup", None, 4, f"plutos-{TODAY - dt.timedelta(days=back)}.dump")
        if back == 4:  # 2 Dec: the broker report came late
            add(back, "05:30", "ibkr_flex_report", "ibkr_flex", 252,
                "Report arrived 4 minutes late", status=warn, requests=3)  # fmt: skip
        else:
            add(back, "05:30", "ibkr_flex_report", "ibkr_flex", 2.1, "11 positions read",
                requests=1)  # fmt: skip
        add(back, "05:31", "filings_check", "sec_edgar", 14,
            "9 companies checked, 1 new filing" if back == 0 else "9 companies checked",
            requests=9)  # fmt: skip
        add(back, "05:32", "statistics", "statistics", 3, "6 series checked", requests=6)
        if back == 3:
            add(back, "01:10", "read_report", "claude", 570, "Read written",
                detail="CrowdStrike", requests=2, model="claude-sonnet-5-5", cost=read)  # fmt: skip
        if (TODAY - dt.timedelta(days=back)).isoweekday() == 1:
            add(back, "05:35", "look_up_dates", "claude", 65, "15 lookups, 2 new dates",
                requests=15, model="claude-haiku-5-5", cost=morning)  # fmt: skip
        for i, time in enumerate(("06:00", "12:00", "18:00")):
            slow = (back == 0 and time == "12:00") or (back in (10, 7) and time == "18:00")
            if slow:
                add(back, time, "news_fetch", "eodhd", 24, "Slow, answered after 2 retries",
                    status=warn, requests=3)  # fmt: skip
            else:
                add(back, time, "news_fetch", "eodhd", 10, "31 items", requests=1)
            linked = "31 items read, 1 linked" if slow else "31 items read, 2 linked"
            share = (Decimal("0.31"), Decimal("0.36"), Decimal("0.33"))[i]
            hour = int(time[:2])
            cost = (news * share).quantize(Decimal("0.0001"))
            add(back, f"{hour:02d}:01", "link_news", "claude", 72 if slow else 58, linked,
                requests=2, model="claude-haiku-5-5", cost=cost)  # fmt: skip
        for quarter in range(1, 57):  # 08:15 to 22:00
            minutes = 480 + quarter * 15
            time = f"{minutes // 60:02d}:{minutes % 60:02d}"
            add(back, time, "wallet_check", "bitcoin_node", 0.31, "No new coins", requests=1)
            if back == 3 and time == "16:15":
                add(back, time, "price_refresh", "eodhd", 30, "No answer after 3 tries",
                    status=fail, requests=3)  # fmt: skip
            else:
                add(back, time, "price_refresh", "eodhd", 3, "19 symbols priced", requests=19)
    return tuple(out)


DEMO_JOB_INFO: dict[str, jobs.JobInfo] = {
    "ibkr_flex_report": jobs.JobInfo("IBKR Flex report", "ibkr_flex"),
    "filings_check": jobs.JobInfo("Filings check", "sec_edgar"),
    "statistics": jobs.JobInfo("Statistics", "statistics"),
    "read_report": jobs.JobInfo("Read a report", "claude"),
    "look_up_dates": jobs.JobInfo("Look up dates", "claude"),
    "news_fetch": jobs.JobInfo("News fetch", "eodhd"),
    "link_news": jobs.JobInfo("Link news", "claude"),
    "price_refresh": jobs.JobInfo("Price refresh", "eodhd"),
    "wallet_check": jobs.JobInfo("Wallet check", "bitcoin_node"),
}
"""The jobs of later steps, as far as the sample runs need their names."""


# --- keys (Settings.dc.html) ---

_ENDINGS: dict[str, str | None] = {
    "eodhd_api_key": "3f9a",
    "ibkr_flex_token": "71c2",
    "ibkr_flex_query_id": None,
    "sec_contact": None,
    "wallet_public_key": "k9w2",
    "anthropic_api_key": "9d2e",
}


def secrets() -> list[SecretStatus]:
    return [SecretStatus(field, True, _ENDINGS[field.name]) for field in FIELDS]
