import logging
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from plutos import jobs
from plutos.collectors import eodhd, flex
from plutos.config import Settings
from plutos.db.models import Kind, Run, RunStatus
from plutos.runs import RunHandle
from plutos.secrets import FIELDS, SecretStore
from plutos.web.api import create_app

KEY = "made-up-key-ABCDEFGH-0123456789-wxyz"
READ_PATHS = ["/api/health", "/api/meta", "/api/secrets", "/api/system", "/api/settings",
              "/api/net-worth", "/api/positions", "/api/market", "/api/openapi.json",
              "/api/coming-up", "/api/news", "/api/market/calendar", "/api/market/news",
              "/api/reports"]  # fmt: skip


def client_for(settings: Settings, sessions) -> httpx.AsyncClient:
    app = create_app(settings, sessions, SecretStore(settings.data_dir))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://plutos.test")


@pytest.fixture
async def api(sessions, tmp_path) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend")
    async with client_for(settings, sessions) as client:
        yield client


@pytest.fixture
async def demo_api(sessions, tmp_path) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend", demo=True)
    async with client_for(settings, sessions) as client:
        yield client


# --- keys ---


async def test_a_saved_key_is_never_sent_back_in_full(api, tmp_path, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    before = (await api.get("/api/secrets")).json()
    assert [s["name"] for s in before] == [f.name for f in FIELDS]
    assert not any(s["is_set"] for s in before)

    saved = await api.put("/api/secrets/eodhd_api_key", json={"value": KEY})
    assert saved.status_code == 200
    assert saved.json() == {
        "name": "eodhd_api_key",
        "label": "API key",
        "source": "eodhd",
        "source_name": "EODHD",
        "is_set": True,
        "ending": "wxyz",
    }
    assert SecretStore(tmp_path).get("eodhd_api_key") == KEY  # it is in the data directory

    for path in READ_PATHS:
        response = await api.get(path)
        assert response.status_code == 200, path
        assert KEY not in response.text, path
        assert KEY[:12] not in response.text, path
    captured = capsys.readouterr()
    assert KEY not in caplog.text + captured.out + captured.err


async def test_a_key_can_be_replaced_and_removed(api):
    await api.put("/api/secrets/anthropic_api_key", json={"value": KEY})
    replaced = await api.put(
        "/api/secrets/anthropic_api_key", json={"value": "other-made-up-key-9999"}
    )
    assert replaced.json()["ending"] == "9999"
    removed = await api.delete("/api/secrets/anthropic_api_key")
    assert removed.json()["is_set"] is False
    listed = {s["name"]: s for s in (await api.get("/api/secrets")).json()}
    assert listed["anthropic_api_key"] == {
        "name": "anthropic_api_key",
        "label": "API key",
        "source": "claude",
        "source_name": "Claude API",
        "is_set": False,
        "ending": None,
    }


async def test_invalid_keys_are_refused_without_echoing_the_value(api):
    unknown = await api.put("/api/secrets/not_a_key", json={"value": KEY})
    assert unknown.status_code == 422 and KEY not in unknown.text
    blank = await api.put("/api/secrets/eodhd_api_key", json={"value": "   "})
    assert blank.status_code == 422
    too_long = await api.put("/api/secrets/eodhd_api_key", json={"value": "k" * 600})
    assert too_long.status_code == 422 and "k" * 600 not in too_long.text
    assert (await api.delete("/api/secrets/not_a_key")).status_code == 422


# --- settings ---


DEFAULTS = {
    "price_refresh": "15min",
    "dates_job": False,
    "news_job": False,
    "reads_job": False,
    "claude_cap_usd": 150.0,
}


async def test_settings_default_and_survive_in_the_database(api, sessions, tmp_path):
    # every Claude job is off until the owner switches it on
    assert (await api.get("/api/settings")).json() == DEFAULTS
    saved = await api.put("/api/settings", json={"price_refresh": "daily"})
    assert saved.status_code == 200
    assert saved.json() == DEFAULTS | {"price_refresh": "daily"}
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend")
    async with client_for(settings, sessions) as restarted:  # a new web process
        assert (await restarted.get("/api/settings")).json()["price_refresh"] == "daily"
    assert (await api.put("/api/settings", json={"price_refresh": "5min"})).status_code == 422


async def test_a_change_of_one_setting_leaves_the_others(api):
    await api.put("/api/settings", json={"news_job": True, "claude_cap_usd": 40})
    saved = (await api.put("/api/settings", json={"price_refresh": "60min"})).json()
    assert saved == DEFAULTS | {"news_job": True, "claude_cap_usd": 40.0, "price_refresh": "60min"}
    # the cap cannot be set above the monthly budget, and not below nothing
    assert (await api.put("/api/settings", json={"claude_cap_usd": 201})).status_code == 422
    assert (await api.put("/api/settings", json={"claude_cap_usd": -1})).status_code == 422
    assert (await api.get("/api/settings")).json()["claude_cap_usd"] == 40.0


# --- System page and the connection test ---


async def test_the_system_page_lists_the_sources_before_anything_ran(api):
    body = (await api.get("/api/system")).json()
    assert len(body["sources"]) == 6
    assert body["runs"] == []
    assert body["claude_test_available"] is False


async def test_the_connection_test_needs_a_key(api, sessions):
    refused = await api.post("/api/jobs/claude-connection-test")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "No Claude API key is set."
    async with sessions() as session:
        assert await session.scalar(select(Run.id)) is None


async def test_the_connection_test_is_queued_once(api, sessions):
    await api.put("/api/secrets/anthropic_api_key", json={"value": KEY})
    assert (await api.get("/api/system")).json()["claude_test_available"] is True

    started = await api.post("/api/jobs/claude-connection-test")
    assert started.status_code == 202
    async with sessions() as session:
        run = await session.get(Run, started.json()["run_id"])
    assert run is not None
    assert (run.job, run.source, run.status) == (
        jobs.CLAUDE_CONNECTION_TEST,
        "claude",
        RunStatus.QUEUED,
    )

    again = await api.post("/api/jobs/claude-connection-test")
    assert again.status_code == 409
    body = (await api.get("/api/system")).json()
    assert body["claude_test_running"] is True
    assert [(r["label"], r["status"]) for r in body["runs"]] == [
        ("Claude connection test", "queued")
    ]


# --- net worth ---


async def test_net_worth_and_positions_are_not_available_before_anything_is_collected(api):
    body = (await api.get("/api/net-worth", params={"range": "1Y"})).json()
    assert body == {
        "range": "1Y",
        "available": False,
        "intraday": False,
        "summary": None,
        "points": [],
    }
    assert (await api.get("/api/net-worth", params={"range": "2Y"})).status_code == 422
    held = (await api.get("/api/positions")).json()
    assert (held["available"], held["positions"], held["no_price"]) == (False, [], [])
    missing = await api.get("/api/positions/US67066G1040")
    assert (missing.status_code, missing.json()) == (
        404,
        {"detail": "Nothing is held under this ISIN."},
    )
    assert (await api.get("/api/positions", params={"range": "2Y"})).status_code == 422


async def test_the_pages_show_what_the_collectors_stored(api, sessions, fake_eodhd):
    samples = Path(__file__).parent / "samples"
    async with sessions() as session:
        await flex.store(session, flex.parse((samples / "flex_report.xml").read_bytes()))
    async with fake_eodhd.client() as http:
        client = eodhd.Client(http, fake_eodhd.key, RunHandle(1, jobs.PRICE_REFRESH))
        table = {("US22788C1053", "IBIS"): "45C.F"}
        await eodhd.refresh(sessions, client, table, with_history=True)

    worth = (await api.get("/api/net-worth", params={"range": "All"})).json()
    assert worth["available"] and worth["summary"]["net_worth"] == 4539.74
    held = (await api.get("/api/positions", params={"range": "1M"})).json()
    assert [p["ticker"] for p in held["positions"]] == ["NVDA", "GOOGL", "GDX", "CRWD", "MWK"]
    assert held["no_price"] == ["MWK on Xetra"]
    page = (await api.get("/api/positions/US02079K3059", params={"range": "1M"})).json()
    assert [line["where"] for line in page["lines"]] == ["Xetra", "Nasdaq"]
    assert page["shares"] == 5
    sold = await api.get("/api/positions/US90353T1007")  # sold positions have no page
    assert sold.status_code == 404


# --- the market ---


async def test_the_market_page_says_not_available_before_anything_is_collected(api):
    body = (await api.get("/api/market")).json()
    assert body["range"] == "1M"
    assert len(body["board"]) == 9 and all(t["value"] is None for t in body["board"])
    assert len(body["sectors"]) == 11 and all(s["change_pct"] is None for s in body["sectors"])
    assert [r["rate"] for r in body["rates"]] == [None, None]
    assert [row["latest"] for row in body["economy"][0]["rows"]] == [None, None]
    assert (await api.get("/api/market", params={"range": "2Y"})).status_code == 422


async def test_the_market_page_shows_what_the_collectors_stored(
    api, sessions, tmp_path, fake_eodhd, fake_statistics
):
    async with fake_eodhd.client() as http:
        client = eodhd.Client(http, fake_eodhd.key, RunHandle(1, jobs.PRICE_REFRESH))
        await eodhd.refresh_market(sessions, client, with_history=True)
    ctx = jobs.JobContext(
        settings=Settings(data_dir=tmp_path),
        sessions=sessions,
        secrets=SecretStore(tmp_path),
        claude=lambda key: pytest.fail("no Claude in a collector"),
        http=fake_statistics.client,
    )
    await jobs.JOBS[jobs.ECB](ctx, RunHandle(2, jobs.ECB))

    body = (await api.get("/api/market", params={"range": "1W"})).json()
    board = {t["id"]: t for t in body["board"]}
    assert board["brent"]["value"] == 98.28 and board["brent"]["daily"]
    assert board["brent"]["as_of"].startswith("2026-12-01")
    assert board["sp500"]["as_of"] == "2026-12-04T21:45:00Z"
    assert all(s["change_pct"] is not None for s in body["sectors"])
    us, euro = body["rates"]
    assert us["rate"] is None  # that office was not asked in this test
    assert euro["rate"] == {"value": 2.5, "day": "2026-12-07"}


# --- what the Claude jobs stored ---


async def test_the_blocks_of_the_claude_jobs_say_not_available_before_a_job_has_run(api):
    coming = (await api.get("/api/coming-up")).json()
    assert (coming["available"], coming["not_announced"]) == (False, [])
    assert len(coming["weeks"]) == 12 and all(w["events"] == [] for w in coming["weeks"])
    for path in ("/api/news", "/api/market/news"):
        assert (await api.get(path)).json() == {"available": False, "items": []}
    calendar = (await api.get("/api/market/calendar")).json()
    assert calendar["available"] is False and len(calendar["rows"]) == 6
    assert all(row["day"] is None and row["source_url"] is None for row in calendar["rows"])
    page = (await api.get("/api/reports")).json()
    assert page["lanes"] == [] and page["season"]["companies"] == 0
    for path in ("/api/reports/US67066G1040", "/api/positions/US67066G1040/brief"):
        missing = await api.get(path)
        assert (missing.status_code, missing.json()) == (
            404,
            {"detail": "Nothing is held under this ISIN."},
        )


async def test_a_held_company_without_a_read_shows_its_page_with_nothing_available(api, hold):
    await hold("US67066G1040", "Nvidia", "NVDA.US")
    await hold("US92189F1066", "Gold Miners Fund", "GDX.US", Kind.FUND)
    brief = (await api.get("/api/positions/US67066G1040/brief")).json()
    assert brief["next_report"] == {"available": False, "day": None, "source_url": None}
    assert brief["news"] == {"available": False, "items": []}
    assert brief["read"]["available"] is False and brief["read"]["verdict"] is None
    page = (await api.get("/api/reports")).json()
    assert [(lane["name"], lane["has_read"]) for lane in page["lanes"]] == [("Nvidia", False)]
    assert (await api.get("/api/reports/US67066G1040")).json()["available"] is False
    # a fund has no report to read
    assert (await api.get("/api/positions/US92189F1066/brief")).json()["read"] is None
    assert (await api.get("/api/reports/US92189F1066")).status_code == 404


async def test_the_system_page_shows_claudes_cost_against_the_budget_and_the_cap(api):
    body = (await api.get("/api/system")).json()
    assert (body["claude_budget_usd"], body["claude_cap_usd"]) == (200.0, 150.0)
    assert len(body["claude_cost_days"]) == 14
    assert all(day["usd"] == 0 and day["parts"] == [] for day in body["claude_cost_days"])
    await api.put("/api/settings", json={"claude_cap_usd": 60})
    assert (await api.get("/api/system")).json()["claude_cap_usd"] == 60.0


# --- demo mode ---


async def test_demo_mode_serves_sample_data_without_any_key(demo_api):
    meta = (await demo_api.get("/api/meta")).json()
    assert meta["demo"] is True and meta["now"].startswith("2026-12-06T22:06")
    worth = (await demo_api.get("/api/net-worth")).json()
    assert worth["range"] == "6M" and worth["available"] and len(worth["points"]) == 181
    assert round(worth["summary"]["net_worth"]) == 24000
    held = (await demo_api.get("/api/positions")).json()
    assert len(held["positions"]) == 11
    assert [p["name"] for p in held["positions"][:2]] == ["Bitcoin", "Nvidia"]
    coins = (await demo_api.get("/api/positions/BTC")).json()
    assert (coins["kind"], round(coins["value"]), len(coins["buys"])) == ("bitcoin", 4900, 38)
    assert [row["label"] for row in coins["stack"]] == [
        "Amount held", "Money put in", "Average buy price",
    ]  # fmt: skip
    brief = (await demo_api.get("/api/positions/BTC/brief")).json()
    assert [n["tag"] for n in brief["news"]["items"]] == ["Bitcoin"]
    assert brief["read"] is None
    page = (await demo_api.get("/api/positions/US67066G1040", params={"range": "1Y"})).json()
    assert (page["name"], page["shares"], page["range"]) == ("Nvidia", 28, "1Y")
    assert (await demo_api.get("/api/positions/US0000000000")).status_code == 404
    assert page["size"] == "Above $1tn"
    figures = (await demo_api.get("/api/positions/US67066G1040/figures")).json()
    assert figures["available"] and figures["blocks"][0]["title"] == "Growth"
    assert round(figures["blocks"][0]["rows"][0]["value"] / 1e9, 1) == 39.0
    fund = (await demo_api.get("/api/positions/US92189F1066/figures")).json()
    assert (fund["available"], fund["blocks"]) == (False, [])
    assert (await demo_api.get("/api/positions/US0000000000/figures")).status_code == 404
    board = (await demo_api.get("/api/market")).json()["board"]
    assert [(t["name"], round(t["value"], 3)) for t in board][4] == ("EUR / USD", 1.164)
    body = (await demo_api.get("/api/system")).json()
    assert [s["status"] for s in body["sources"]] == ["ok"] * 6
    assert body["runs"][0]["label"] == "Price refresh"
    assert body["claude_test_available"] is False
    secrets = (await demo_api.get("/api/secrets")).json()
    assert all(s["is_set"] for s in secrets)


async def test_demo_mode_shows_the_blocks_of_the_claude_jobs_without_any_key(demo_api, sessions):
    coming = (await demo_api.get("/api/coming-up")).json()
    assert coming["available"] and coming["weeks"][0]["events"][0]["time"] == "20:00"
    assert [n["name"] for n in coming["not_announced"]] == ["Anthropic", "SpaceX", "Tesla"]
    assert len((await demo_api.get("/api/news")).json()["items"]) == 6
    assert len((await demo_api.get("/api/market/news")).json()["items"]) == 3
    calendar = (await demo_api.get("/api/market/calendar")).json()
    assert calendar["available"] and calendar["rows"][0]["name"] == "Rate decision"
    page = (await demo_api.get("/api/reports")).json()
    assert (page["season"]["read"], page["season"]["next"]["name"]) == (9, "TSMC")
    read = (await demo_api.get("/api/reports/US67066G1040")).json()
    assert read["available"] and read["word"] == "more" and len(read["history"]) == 8
    brief = (await demo_api.get("/api/positions/US67066G1040/brief")).json()
    assert brief["next_report"]["day"] == "2027-02-25"
    assert len(brief["news"]["items"]) == 2 and brief["read"]["available"]
    fund = (await demo_api.get("/api/positions/US92189F1066/brief")).json()
    assert fund["read"] is None and fund["next_report"]["available"] is False
    switches = (await demo_api.get("/api/settings")).json()
    assert (switches["dates_job"], switches["news_job"], switches["reads_job"]) == (True,) * 3
    cost = (await demo_api.get("/api/system")).json()
    assert cost["claude_cap_usd"] == 150.0 and len(cost["claude_cost_days"]) == 14
    # the sample blocks are served without a single job being queued
    async with sessions() as session:
        assert await session.scalar(select(Run.id)) is None


async def test_demo_mode_changes_nothing_and_hides_real_keys(demo_api, sessions, tmp_path):
    SecretStore(tmp_path).set("eodhd_api_key", KEY)  # a real key on the same machine
    listed = {s["name"]: s for s in (await demo_api.get("/api/secrets")).json()}
    assert listed["eodhd_api_key"]["ending"] == "3f9a"  # the sample ending, not "wxyz"

    for response in [
        await demo_api.put("/api/secrets/eodhd_api_key", json={"value": "another-made-up-key"}),
        await demo_api.delete("/api/secrets/eodhd_api_key"),
        await demo_api.put("/api/settings", json={"price_refresh": "daily"}),
        await demo_api.post("/api/jobs/claude-connection-test"),
    ]:
        assert response.status_code == 409
    assert SecretStore(tmp_path).get("eodhd_api_key") == KEY
    async with sessions() as session:
        assert await session.scalar(select(Run.id)) is None


# --- frontend ---


async def test_the_built_frontend_is_served_for_every_page_path(sessions, tmp_path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>plutos</title>")
    (web / "assets" / "app.js").write_text("console.log('plutos')")
    (web / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secrets.json").write_text("{}")
    settings = Settings(data_dir=tmp_path, web_dir=web)
    async with client_for(settings, sessions) as client:
        for path in ["/", "/system", "/settings", "/positions/anything"]:
            page = await client.get(path)
            assert page.status_code == 200 and "<title>plutos</title>" in page.text, path
            assert page.headers["cache-control"] == "no-cache"
        assert (await client.get("/assets/app.js")).text == "console.log('plutos')"
        assert (await client.get("/favicon.svg")).text == "<svg/>"
        assert (await client.get("/api/nothing")).status_code == 404
        assert (await client.get("/api/health")).json() == {"status": "ok"}
        # nothing outside the frontend directory is ever served
        outside = await client.get("/../secrets.json")
        assert "<title>plutos</title>" in outside.text or outside.status_code == 404
        encoded = await client.get("/%2e%2e/secrets.json")
        assert "<title>plutos</title>" in encoded.text or encoded.status_code == 404


async def test_without_a_built_frontend_only_the_api_answers(api):
    assert (await api.get("/")).status_code == 404
    assert Path("/opt/plutos/web").name == Settings().web_dir.name
