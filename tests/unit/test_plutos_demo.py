"""Demo mode serves the mockup's sample values."""

import datetime as dt

import pytest

from plutos import demo, jobs, system
from plutos.networth import RANGES


def demo_system() -> system.SystemOut:
    return system.build(
        list(demo.runs()),
        demo.NOW,
        demo.TZ,
        claude_test_available=False,
        job_info=demo.DEMO_JOB_INFO | jobs.JOB_INFO,
    )


@pytest.mark.parametrize("range_", RANGES)
def test_every_range_ends_at_the_mockups_net_worth(range_):
    out = demo.net_worth(range_)
    assert out.available and out.summary is not None
    assert out.points[-1].value == pytest.approx(24000)
    assert out.summary.net_worth == pytest.approx(24000)
    assert 2 <= len(out.points) <= 241
    times = [p.t for p in out.points]
    assert times == sorted(times) and len(set(times)) == len(times)
    assert out.summary.change == pytest.approx(
        out.points[-1].value - out.points[0].value, abs=1e-6
    ) or (not out.intraday)


def test_the_day_range_runs_from_8_to_22_in_five_minute_steps():
    out = demo.net_worth("1D")
    assert out.intraday and len(out.points) == 85
    assert out.points[0].t == dt.datetime(2026, 12, 6, 8, 0, tzinfo=demo.TZ)
    assert out.points[-1].t == dt.datetime(2026, 12, 6, 22, 0, tzinfo=demo.TZ)
    assert out.summary is not None and out.summary.added is None
    assert out.points[0].performance_pct == 0


def test_the_week_range_is_hourly_and_ends_now():
    out = demo.net_worth("1W")
    assert len(out.points) == 120
    assert out.points[-1].t == dt.datetime(2026, 12, 6, 22, 0, tzinfo=demo.TZ)
    assert out.points[0].t == dt.datetime(2026, 11, 29, 22, 0, tzinfo=demo.TZ)


def test_daily_ranges_are_dated_and_leave_added_money_out_of_the_performance():
    out = demo.net_worth("6M")
    assert not out.intraday and len(out.points) == 180
    assert out.points[-1].t.date() == dt.date(2026, 12, 6)
    assert out.points[0].t.date() == dt.date(2026, 6, 10)
    assert out.summary is not None and out.summary.added is not None
    # the owner adds the same amount every day in the sample data
    assert out.summary.added == pytest.approx(180 * demo.net_worth("1M").summary.added / 30)  # type: ignore[union-attr]
    assert out.summary.performance_pct == pytest.approx(out.points[-1].performance_pct)
    # the walk is fixed: the same numbers on every call and in every process
    assert out.points[0].value == pytest.approx(demo.net_worth("6M").points[0].value)


def test_long_ranges_are_thinned_but_keep_first_and_last_day():
    out = demo.net_worth("All")
    assert len(out.points) <= 241
    assert out.points[-1].t.date() == dt.date(2026, 12, 6)
    assert out.points[0].t.date() == dt.date(2026, 12, 6) - dt.timedelta(days=2199)


def test_sample_runs_give_every_source_a_status():
    out = demo_system()
    by_id = {s.id: s for s in out.sources}
    assert all(s.status == "ok" for s in out.sources)
    assert by_id["eodhd"].used_today == "59 runs · 1,069 calls"
    assert by_id["ibkr_flex"].used_today == "1 run · 1 call"
    assert by_id["bitcoin_node"].used_today == "56 runs · 56 calls"
    assert by_id["claude"].used_today.startswith("3 runs · $0.")
    # the mockup's 14-day strips: EODHD slow on three days and failed on one, IBKR late once
    strip = [d.status for d in by_id["eodhd"].days]
    assert [i for i, s in enumerate(strip) if s == "warning"] == [3, 6, 13]
    assert [i for i, s in enumerate(strip) if s == "failed"] == [10]
    assert [i for i, d in enumerate(by_id["ibkr_flex"].days) if d.status == "warning"] == [9]
    assert 0 < out.claude_cost_month_usd < 5
    assert not out.claude_test_available


def test_sample_runs_read_like_the_mockups_list():
    out = demo_system()
    first = out.runs[0]
    assert (first.label, first.result, first.repeats) == ("Price refresh", "19 symbols priced", 55)
    assert first.at == dt.datetime(2026, 12, 6, 22, 0, tzinfo=demo.TZ)
    labels = {r.label for r in out.runs}
    assert {
        "Link news",
        "IBKR Flex report",
        "Read a report, CrowdStrike",
        "Database backup",
    } <= labels
    read = next(r for r in out.runs if r.job == "read_report")
    assert (read.cost_usd, read.duration_ms, read.model) == (0.84, 570_000, "claude-sonnet-5-5")
    assert all(r.at <= demo.NOW for r in out.runs)


def test_sample_keys_are_set_and_show_the_mockups_endings():
    by_name = {s.field.name: s for s in demo.secrets()}
    assert all(s.is_set for s in by_name.values())
    assert by_name["eodhd_api_key"].ending == "3f9a"
    assert by_name["ibkr_flex_token"].ending == "71c2"
    assert by_name["wallet_public_key"].ending == "k9w2"
