"""The real image, three services, a browser's view of them. Tests run in file order."""

import httpx
from conftest import GOOD_KEY, Stack, wait_for

BAD_KEY = "sk-e2e-made-up-key-that-is-wrong-9999"
READ_PATHS = ["/api/secrets", "/api/system", "/api/meta", "/api/settings", "/api/net-worth", "/"]


def secrets(web: httpx.Client) -> dict[str, dict]:
    return {s["name"]: s for s in web.get("/api/secrets").json()}


STATISTICS = {
    "statistics_ny_fed": "US rate 3.89% on 3 Dec 2026",
    "statistics_bls": "Price index 337.511 for Oct 2026 · unemployment 4.0% for Nov 2026",
    "statistics_umich": "Consumer mood 51.5 for Nov 2026",
    "statistics_ecb": "Euro rate 2.5% on 7 Dec 2026",
    "statistics_eurostat": "Euro inflation 3.7% for Nov 2026",
}
"""What each office's recorded answer (`tests/unit/samples/statistics`) ends with."""


def latest_run(web: httpx.Client, *jobs: str) -> dict | None:
    """The newest run, or the newest of the given jobs. The statistics offices need no
    key, so their runs appear by themselves soon after the start."""
    runs = web.get("/api/system").json()["runs"]
    return next((r for r in runs if not jobs or r["job"] in jobs), None)


def finished_test_run(web: httpx.Client, run_id: int) -> dict:
    def probe() -> dict | None:
        run = next((r for r in web.get("/api/system").json()["runs"] if r["id"] == run_id), None)
        return run if run and run["status"] in ("ok", "warning", "failed") else None

    return wait_for(probe, what=f"run {run_id} to finish")


def test_exactly_three_services_plus_the_fakes_are_running(stack: Stack):
    services = stack.compose("ps", "--services", "--status", "running").stdout.split()
    assert sorted(services) == ["fake-anthropic", "fake-statistics", "postgres", "web", "worker"]


def test_the_empty_app_opens_with_every_page(web: httpx.Client):
    for path in ["/", "/positions", "/reports", "/market", "/system", "/settings"]:
        page = web.get(path)
        assert page.status_code == 200, path
        assert "<title>plutos</title>" in page.text, path
    script = web.get("/").text.split('src="')[1].split('"')[0]
    assert web.get(script).status_code == 200
    meta = web.get("/api/meta").json()
    assert meta["demo"] is False and meta["timezone"] == "Europe/Berlin"
    assert web.get("/api/net-worth").json()["available"] is False
    assert web.get("/api/positions").json()["available"] is False
    # a position page is the same app; what it asks the API for is not there yet
    assert "<title>plutos</title>" in web.get("/positions/US0000000001").text
    assert web.get("/api/positions/US0000000001").status_code == 404


def test_the_system_page_lists_the_sources_and_no_test_without_a_key(web: httpx.Client):
    body = web.get("/api/system").json()
    assert [s["name"] for s in body["sources"]] == [
        "IBKR Flex query",
        "EODHD",
        "SEC EDGAR",
        "Bitcoin node",
        "Official statistics",
        "Claude API",
    ]
    assert body["claude_test_available"] is False
    assert web.post("/api/jobs/claude-connection-test").status_code == 409


def test_the_statistics_offices_are_asked_without_a_key_and_fill_the_market_page(
    web: httpx.Client, offices: httpx.Client
):
    def finished() -> dict[str, dict] | None:
        runs = web.get("/api/system").json()["runs"]
        last = {r["job"]: r for r in reversed(runs) if r["job"] in STATISTICS}
        done = all(r["status"] in ("ok", "warning", "failed") for r in last.values())
        return last if len(last) == len(STATISTICS) and done else None

    # the worker looks once a minute; none of the five needs a key
    runs = wait_for(finished, timeout=150, what="the five statistics collectors")
    assert {job: (r["status"], r["result"]) for job, r in runs.items()} == {
        job: ("ok", result) for job, result in STATISTICS.items()
    }
    asked = [r["host"] for r in offices.get("/requests").json()["requests"]]
    assert sorted(asked) == [
        "api.bls.gov",
        "data-api.ecb.europa.eu",
        "ec.europa.eu",
        "markets.newyorkfed.org",
        "www.sca.isr.umich.edu",
    ]  # each office once, and nothing went to a real one

    system = web.get("/api/system").json()
    statistics = next(s for s in system["sources"] if s["name"] == "Official statistics")
    assert (statistics["status"], statistics["status_text"]) == ("ok", "Fine")

    market = web.get("/api/market").json()
    us, euro = market["rates"]
    assert us["rate"] == {"value": 3.89, "day": "2026-12-03"}
    assert euro["rate"] == {"value": 2.5, "day": "2026-12-07"}
    assert euro["inflation"] == {"value": 3.7, "day": "2026-11-01"}
    # October 2025 was never published, so the newest yearly change is September's
    assert us["inflation"]["day"] == "2026-09-01"
    rows = {row["id"]: row["latest"] for row in market["economy"][0]["rows"]}
    assert rows["unemployment"] == {"value": 4.0, "day": "2026-11-01"}
    assert rows["consumer_mood"] == {"value": 51.5, "day": "2026-11-01"}
    # the board and the sectors come from EODHD, whose key is not set
    assert len(market["board"]) == 9 and all(t["value"] is None for t in market["board"])
    assert len(market["sectors"]) == 11
    assert all(s["change_pct"] is None for s in market["sectors"])


def test_an_office_that_does_not_answer_is_on_the_system_page(
    stack: Stack, web: httpx.Client, offices: httpx.Client
):
    assert offices.post("/break", json={"host": "ec.europa.eu", "status": 503}).status_code == 200
    result = stack.compose(
        "exec", "-T", "worker", "python", "-m", "plutos", "collect", "euro-inflation", check=False
    )
    assert result.returncode == 1
    assert "Euro inflation (Eurostat): failed" in result.stdout
    assert "Eurostat answered with HTTP status 503." in result.stdout
    run = latest_run(web, "statistics_eurostat")
    assert run is not None and run["status"] == "failed"
    system = web.get("/api/system").json()
    statistics = next(s for s in system["sources"] if s["name"] == "Official statistics")
    assert statistics["status"] == "failed"
    assert statistics["status_text"].startswith("Euro inflation (Eurostat): ")
    # what was collected before stays on the page
    assert web.get("/api/market").json()["rates"][1]["inflation"]["value"] == 3.7

    offices.post("/mend")
    again = stack.compose(
        "exec", "-T", "worker", "python", "-m", "plutos", "collect", "euro-inflation", check=False
    )
    assert again.returncode == 0, again.stdout
    assert STATISTICS["statistics_eurostat"] in again.stdout


CLAUDE_JOBS = ("dates_lookup", "news_collect", "news_link", "report_reads")


def test_a_fresh_start_sends_nothing_to_claude(web: httpx.Client, fake: httpx.Client):
    # the worker has been looking for due jobs since it started (the statistics offices
    # were asked by themselves); every Claude job is off, as it comes
    chosen = web.get("/api/settings").json()
    assert (chosen["dates_job"], chosen["news_job"], chosen["reads_job"]) == (False,) * 3
    assert fake.get("/requests").json()["requests"] == []
    assert latest_run(web, *CLAUDE_JOBS) is None
    assert all(day["usd"] == 0 for day in web.get("/api/system").json()["claude_cost_days"])


def test_a_saved_key_is_set_but_never_sent_back(web: httpx.Client):
    saved = web.put("/api/secrets/anthropic_api_key", json={"value": GOOD_KEY})
    assert saved.status_code == 200
    assert saved.json()["is_set"] is True and saved.json()["ending"] == "0001"
    assert GOOD_KEY not in saved.text
    for path in READ_PATHS:
        assert GOOD_KEY not in web.get(path).text, path


def test_the_connection_test_runs_in_the_worker_and_records_usage_and_cost(
    web: httpx.Client, fake: httpx.Client
):
    started = web.post("/api/jobs/claude-connection-test")
    assert started.status_code == 202
    run = finished_test_run(web, started.json()["run_id"])

    assert run["status"] == "ok", run
    assert run["label"] == "Claude connection test"
    assert run["model"] == "claude-haiku-5-5"
    assert run["result"] == "Answered (end_turn) · 14 tokens in, 4 out"
    # 14 tokens in and 4 out at Haiku 5.5 prices: a fraction of a cent, but not nothing
    assert 0 < run["cost_usd"] < 0.001

    system = web.get("/api/system").json()
    claude = system["sources"][-1]
    assert (claude["status"], claude["status_text"]) == ("ok", "Fine")
    assert claude["used_today"].startswith("1 run")
    assert system["claude_cost_month_usd"] > 0
    assert system["claude_test_running"] is False

    [request] = fake.get("/requests").json()["requests"]
    assert request["authorized"] is True
    assert (request["path"], request["model"]) == ("/v1/messages", "claude-haiku-5-5")


def test_the_key_and_the_runs_survive_stopping_and_starting_the_containers(
    stack: Stack, web: httpx.Client
):
    before = latest_run(web, "claude_connection_test")
    assert before is not None
    assert stack.compose("down").returncode == 0  # containers gone, volumes kept
    up = stack.up()
    assert up.returncode == 0, up.stderr

    assert secrets(web)["anthropic_api_key"] == {
        "name": "anthropic_api_key",
        "label": "API key",
        "source": "claude",
        "source_name": "Claude API",
        "is_set": True,
        "ending": "0001",
    }
    assert latest_run(web, "claude_connection_test") == before
    assert web.get("/api/system").json()["claude_test_available"] is True


def test_a_wrong_key_fails_the_test_with_the_reason_and_without_the_key(web: httpx.Client):
    assert web.put("/api/secrets/anthropic_api_key", json={"value": BAD_KEY}).status_code == 200
    started = web.post("/api/jobs/claude-connection-test")
    run = finished_test_run(web, started.json()["run_id"])

    assert run["status"] == "failed", run
    assert "invalid x-api-key" in run["result"]
    assert run["cost_usd"] is None
    claude = web.get("/api/system").json()["sources"][-1]
    assert claude["status"] == "failed"
    assert BAD_KEY not in web.get("/api/system").text


def test_settings_survive_too(web: httpx.Client):
    assert web.put("/api/settings", json={"price_refresh": "60min"}).status_code == 200
    chosen = web.get("/api/settings").json()
    assert chosen["price_refresh"] == "60min"
    assert (chosen["dates_job"], chosen["news_job"], chosen["reads_job"]) == (False,) * 3


def test_a_backup_can_be_written_into_the_data_directory(stack: Stack):
    result = stack.compose("exec", "-T", "worker", "python", "-m", "plutos", "backup", check=False)
    assert result.returncode == 0, result.stderr
    listing = stack.compose("exec", "-T", "worker", "ls", "/data/backups").stdout
    assert listing.startswith("plutos-") and listing.strip().endswith(".dump")


def test_no_key_ever_reaches_the_logs(stack: Stack):
    logs = stack.logs()
    assert "worker started" in logs  # these are the right logs
    assert GOOD_KEY not in logs
    assert BAD_KEY not in logs


def test_the_image_ships_the_listing_override_list(stack: Stack):
    code = (
        "from plutos.collectors import overrides; from plutos.config import Settings; "
        "print(overrides.load(Settings.load().config_dir))"
    )
    result = stack.compose("exec", "-T", "worker", "python", "-c", code, check=False)
    assert result.returncode == 0, result.stderr
    assert "('US22788C1053', 'IBIS'): '45C.F'" in result.stdout


def test_a_collector_without_its_keys_fetches_nothing_and_says_so(stack: Stack, web: httpx.Client):
    assert secrets(web)["ibkr_flex_token"]["is_set"] is False
    result = stack.compose(
        "exec", "-T", "worker", "python", "-m", "plutos", "collect", "ibkr-flex", check=False
    )
    assert result.returncode == 1
    assert "IBKR Flex report: failed" in result.stdout
    assert "The key for this source is not set in Settings." in result.stdout
    # the run is on the System page like any other
    run = latest_run(web, "ibkr_flex_report")
    assert run is not None and run["status"] == "failed"
    assert web.get("/api/positions").json()["available"] is False


DUE_ON_A_MONDAY_MORNING = """
import asyncio, datetime as dt
from zoneinfo import ZoneInfo
from plutos import schedule
from plutos.config import Settings
from plutos.db.session import create_engine, create_sessionmaker
from plutos.secrets import SecretStore

async def main():
    settings = Settings.load()
    engine = create_engine(settings.database_url)
    try:
        async with create_sessionmaker(engine)() as session:
            now = dt.datetime(2026, 12, 7, 7, 15, tzinfo=ZoneInfo(settings.timezone))
            secrets = SecretStore(settings.data_dir)
            print("due:", sorted(await schedule.due(session, settings, secrets, now)))
    finally:
        await engine.dispose()

asyncio.run(main())
"""
"""What the worker's scheduler would start on Monday, 7 Dec 2026 at 07:15, when the moment
of every Claude job has just passed: asked inside the running worker container, with its
database and its keys."""


def test_with_the_key_set_and_every_job_off_nothing_is_sent_to_claude(
    stack: Stack, web: httpx.Client, fake: httpx.Client
):
    # the Claude key is set and accepted; the switches are as they come: off
    assert web.put("/api/secrets/anthropic_api_key", json={"value": GOOD_KEY}).status_code == 200
    chosen = web.get("/api/settings").json()
    assert (chosen["dates_job"], chosen["news_job"], chosen["reads_job"]) == (False,) * 3
    before = fake.get("/requests").json()["requests"]

    # the scheduler starts none of them, even at the moment each would be due
    due = stack.compose("exec", "-T", "worker", "python", "-c", DUE_ON_A_MONDAY_MORNING)
    assert "due: [" in due.stdout, due.stderr
    for job in CLAUDE_JOBS:
        assert job not in due.stdout

    # started by hand, each stops before it reads a key or opens a connection
    for name in ("dates", "news-links", "reads"):
        result = stack.compose(
            "exec", "-T", "worker", "python", "-m", "plutos", "collect", name, check=False
        )
        assert result.returncode == 1, name
        assert "This job is switched off in Settings." in result.stdout, name
    for job in ("dates_lookup", "news_link", "report_reads"):
        run = latest_run(web, job)
        assert run is not None and run["status"] == "failed" and run["cost_usd"] is None
        assert run["result"] == "This job is switched off in Settings."

    # the fake Claude API has seen nothing but the connection tests from before
    assert fake.get("/requests").json()["requests"] == before


def test_demo_mode_shows_sample_data_and_changes_nothing(stack: Stack, web: httpx.Client):
    up = stack.up(PLUTOS_DEMO="true")  # recreates worker and web with the switch set
    assert up.returncode == 0, up.stderr

    assert web.get("/api/meta").json()["demo"] is True
    worth = web.get("/api/net-worth", params={"range": "1Y"}).json()
    assert worth["available"] is True and len(worth["points"]) > 100
    assert round(worth["summary"]["net_worth"]) == 19100
    assert worth["summary"]["market_pct"] is not None
    held = web.get("/api/positions", params={"range": "1Y"}).json()
    assert held["available"] is True and len(held["positions"]) == 10
    assert round(sum(p["value"] for p in held["positions"])) == 19100
    first = held["positions"][0]
    one = web.get(f"/api/positions/{first['isin']}", params={"range": "1Y"}).json()
    assert one["name"] == first["name"] and len(one["points"]) > 100 and one["buys"]
    market = web.get("/api/market", params={"range": "1Y"}).json()
    assert [t["name"] for t in market["board"]][:3] == ["S&P 500", "Nasdaq 100", "World"]
    assert all(t["value"] is not None and t["as_of"] is not None for t in market["board"])
    assert len(market["sectors"]) == 11
    assert all(s["change_pct"] is not None for s in market["sectors"])
    assert [r["name"] for r in market["rates"]] == ["United States", "Euro area"]
    assert all(r["rate"] and r["inflation"] and len(r["months"]) == 36 for r in market["rates"])
    # a collector does not run on sample data
    refused = stack.compose(
        "exec", "-T", "worker", "python", "-m", "plutos", "collect", "prices", check=False
    )
    assert refused.returncode != 0 and "Demo mode fetches nothing." in refused.stderr
    system = web.get("/api/system").json()
    assert all(s["status"] == "ok" for s in system["sources"])
    assert len(system["runs"]) > 20
    # the real key saved above is neither shown nor changed
    assert secrets(web)["anthropic_api_key"]["ending"] != "9999"
    assert web.put("/api/secrets/eodhd_api_key", json={"value": GOOD_KEY}).status_code == 409
    assert web.post("/api/jobs/claude-connection-test").status_code == 409
    assert "<title>plutos</title>" in web.get("/").text
