# plutos build plan

Status: draft of 7 Dec 2026, written after the source check. Nothing is built yet.

plutos is a private site on the Umbrel that shows the owner's IBKR positions and Bitcoin:
what they are worth, how they move, what the companies report and what is coming up.
The design is the mockup (Overview, Positions, one page per position, Reports, Market,
System, Settings). This plan says in which order it gets built, from which sources, and
how every figure is defined.

## Rules that hold everywhere

- **Pull only.** No notifications of any kind.
- **Read only.** plutos never trades and never gives buy or sell advice. The IBKR
  connection can only read; the wallet connection uses the public key only.
- **"Not available" instead of workarounds.** Where a source does not deliver a figure,
  the page says "not available". No per-company special cases, no calculated substitutes,
  no extra source added to fill one gap.
- **By kind, never by name.** Every position is a company, a fund or Bitcoin. Code may
  branch on the kind, never on a ticker. Tickers appear only as data, in the listing
  override list.
- **Rules first, Claude second.** Whatever a rule can compute is computed. Claude is used
  only where something has to be read or judged, always with a fixed input and a fixed
  output layout.
- **No flags, no explainer blocks** in the pages.
- **Tests never call a real source.** They run on recorded answers.

## Sources

All of them were checked on 6 Dec 2026 (`checks/`, a folder on the development machine
that is not part of the repository). "Live" means it answered with the
owner's own key or without one.

| Source | What plutos takes from it | Checked |
|---|---|---|
| IBKR Flex query | Positions with cost basis, trades, dividends, daily stock value in euros, daily exchange rates | Live |
| EODHD, EUR 19.99 plan | Prices (history and 15-20 min delayed), EUR / USD, Bitcoin price, indices, gold, silver, Brent, sector funds, news, ticker lookup by name and ISIN | Live |
| SEC EDGAR | Quarterly figures with history, the reports, results announcements with time, insider filings | Live |
| Bitcoin node on the Umbrel, asked through the Electrum server app next to it | Coins received by the BitBox02 wallet, read with its public key | Not yet: node not installed |
| Official statistics | US rate (New York Fed), US prices and unemployment (labour statistics office), consumer mood (University of Michigan), euro rate (ECB), euro inflation (Eurostat) | Live |
| Claude API | Reads reports, links news to positions, looks up dates | Not yet: see "Claude" below |

Known gaps, shown as "not available":

- TSMC quarterly figures (EDGAR has them yearly only).
- Gross margin for Alphabet and SpaceX; margins, research, equipment spending and debt for
  Interactive Brokers (not reported by these companies).
- All figures for Anthropic until its first quarterly report (listed 18 Nov 2026).
- Company figures for funds (the gold miners fund).
- Gold and silver during the day (daily values only).
- Sector tile size by index weight (no source). Tiles are equal in size.
- Brent can be several trading days behind; the tile shows the date of its value.

## Architecture

The flow is the one the owner set: good source, then a pipeline where needed, then the GUI.

```
 IBKR Flex   EODHD   EDGAR   Bitcoin node   statistics offices
     │         │       │          │                │
     ▼         ▼       ▼          ▼                ▼
 ┌──────────────── collectors (one per source) ────────────────┐
 │ scheduled, read-only, each records when it last succeeded   │
 └───────────────────────────────┬─────────────────────────────┘
                                 ▼
                        Postgres (everything fetched is kept)
                                 │
              ┌──────────────────┴──────────────────┐
              ▼                                     ▼
   rules: values, performance,           Claude jobs: read a report,
   splits, what moved, figures           link news, look up dates
              └──────────────────┬──────────────────┘
                                 ▼
                 JSON API (Python)  ──►  web app (TypeScript)
                                 ▲
                        browser, behind the Umbrel login
```

plutos starts as a copy of athena's scaffolding and follows athena's decisions
(`athena/docs/decisions.md`), so nothing here is a new choice:

- One private repository; Python 3.13 with uv; Postgres, also as the job queue;
  asyncio and APScheduler; no Redis, Celery or Kubernetes.
- Web app: React, Vite and TypeScript on a FastAPI JSON API; the built frontend is served
  by the Python process; API types are generated from the backend.
- One image from GHCR, three services: `postgres`, `worker` (collectors and jobs) and
  `web` (API and frontend). Installed through the olymp store as `olymp-plutos`.
- Secrets (keys, tokens, the wallet's public key) live in the app's data directory on the
  Umbrel, written by the Settings page. Never in the repository or the store.
- Reached only inside the tailnet, behind the Umbrel login.
- Daily database backup into the data directory, as athena does.
- Work on branches with pull requests; lint, types and tests required on `main`.

### What is stored

In plain words, the tables are:

- **Instruments**: one row per ISIN with its kind, its listings and the EDGAR number.
- **Trades, dividends, positions**: as IBKR reports them.
- **Prices**: daily closes and the latest quote per listing; exchange rates.
- **Net worth per day**: one row per day, stocks and Bitcoin separately.
- **Bitcoin arrivals**: coins received, the estimated cost and the owner's correction.
- **Company figures**: figure, period, value, the tag it came from, the filing date.
- **Filings**: results announcements, reports, insider filings.
- **News**: items as delivered, plus the links to positions that the pipeline decided.
- **Reads**: one fixed-layout record per company and quarter, with the documents it used.
- **Dates**: coming report dates and economy dates, each with where it was found.
- **Statistics**: the rate, inflation, unemployment and mood series.
- **Watchlist and settings.**
- **Runs**: every collector and pipeline run with time, result and usage. The System page
  reads only this.

### Demo mode

The mockup's invented data becomes a fixed demo data set behind the same API. Tests
and screenshots use demo mode; real data never leaves the Umbrel.

## Definitions

These hold on every page.

- **Position**: everything held under one ISIN. a company's Xetra line and its Nasdaq line
  are one position.
- **Held listing**: the exchange a line is held on (from IBKR). **Main listing**: the
  company's US listing, found by ISIN.
- **Value of a position, in euros**: shares times the price of the held listing. Where
  EODHD does not carry the held listing, a short override list names the listing to use
  instead (the example in the sample data: a Xetra line priced from Frankfurt, `45C.F`). A line
  with neither a match nor an entry shows "no price" and a warning on the System page.
  There is no automatic fallback and no currency conversion.
- **Company view**: chart, news and figures on a position page always use the main
  listing, so a company looks the same whichever line is held.
- **Net worth**: value of all open positions plus Bitcoin. Cash at IBKR is not part of it.
- **Net worth history**: for stocks, IBKR's own daily stock value in euros, from the first
  day of the account; for Bitcoin, coins held that day times that day's price.
- **Added by you**: in a range, the euros spent on buys minus the euros received from
  sells, plus the cost of Bitcoin that arrived.
- **Change**: net worth at the end of the range minus net worth at its start, in euros.
- **Performance**: the return over the range with "added by you" taken out, so buying
  does not count as gain. Computed day by day and chained. Dividends count as gain.
  Sold positions count for the days they were held and have no page of their own.
- **Paid**: what the open shares cost in euros, each buy at the exchange rate of its day.
  For Bitcoin, the day's price at arrival until the owner corrects it.
- **Versus market**: plutos' performance next to the S&P 500 over the same range. This
  is the only yardstick and not a setting. It is taken as a fund on the S&P 500 in euros
  that reinvests its dividends, so the comparison is in the owner's currency and counts
  dividends on both sides. (The Market page shows the index itself.)
- **Price age**: share prices are 15 to 20 minutes behind; how often they are fetched is
  the one refresh setting (once a day, every 60 minutes, every 15 minutes).
- **A figure's quarter**: cash-flow figures arrive as year-to-date and are turned into
  single quarters by subtraction. Where a company's tag for a figure is not in the list
  of accepted tags, the figure is "not available", never a guess.

## Claude

Claude runs unattended on the Umbrel for three jobs. Each has a fixed input, a fixed
output layout that is checked before it is stored, and a stored reference to what it read.

| Job | Input | Output | When |
|---|---|---|---|
| Read a report | The results announcement and the quarterly report from EDGAR | The read in the fixed layout of the Reports page | Once per company and quarter, when the announcement appears |
| Link news | News items for held and watched tickers | For each item: which positions it is really about, what happened, why it matters | A few times a day |
| Look up dates | A company's investor page; the calendars of the central banks and statistics offices | A firm date with its source, or "not announced" | Weekly, and after each report |

A failed or doubtful job stores nothing; the page shows "not available" and the System
page shows the failure.

How the runs work:

- **Through the Claude API, with a budget of 200 US dollars a month** that the owner set
  for plutos on 7 Dec 2026. This differs from athena, which uses the subscription only;
  it is the owner's decision for plutos. plutos gets its own workspace and key in the
  Claude Console, with the monthly limit set there, and keeps the key with its other
  secrets.
- **Called from Python** with the official `anthropic` package.
- **One model per job**, the cheapest that is expected to do it (table below). The owner
  asked for this instead of the largest model everywhere.
- **Fixed output**: each job sends a JSON schema (structured outputs). A run that the
  model declines or that returns nothing matching the schema counts as failed.
- **Tools**: the report and news jobs get no tools, only the text handed to them. The
  dates job gets the API's web search tool and nothing else.
- **Cost**: every answer reports its tokens; plutos multiplies them by the price list and
  stores the dollars per run. The System page shows cost per job and day against the
  budget. A second cap inside plutos (Settings, "Pipeline and budget") stops the jobs
  before the Console limit is reached.
- **Cheaper where waiting is fine**: the one-time reading of the last eight quarters goes
  through the Batch API at half price.
- **Demo mode**: runs no Claude jobs; it shows stored sample reads only.

### Which model for which job

From Anthropic's documentation, read on 7 Dec 2026. The documentation says what each
model is meant for but gives no accuracy figures for jobs like these, so this is a
starting choice that the test below confirms or changes.

| Job | Starts on | If the test fails | Why | Main risk |
|---|---|---|---|---|
| Read a report | `claude-sonnet-5-5` | `claude-opus-5-5` | Needs judgement across 100,000+ tokens; the cost is small on any model | A plausible wrong number (wrong period, adjusted instead of reported) |
| Link news | `claude-haiku-5-5` | `claude-sonnet-5-5` | High-volume classification is what this model is documented for | A link on a passing mention |
| Look up dates | `claude-haiku-5-5` | `claude-sonnet-5-5` | One fact per lookup | Last quarter's date or an estimated one |

Expected cost per month, from assumed volumes (list prices per million tokens in / out:
Opus 5.5 4 / 20 dollars, Sonnet 5.5 2 / 10, Haiku 5.5 0.10 / 0.50; web search 10 dollars
per 1,000 searches):

| Job | On the starting model | If everything ran on Opus 5.5 |
|---|---|---|
| Read a report (3 to 4 a month) | about 1 dollar | about 2 dollars |
| Link news (about 100 items a day) | under 1 dollar | about 25 dollars |
| Look up dates (about 15 a week) | about 1.50 dollars | about 11 dollars |
| Once: the last eight quarters, as a batch | about 10 dollars | about 20 dollars |

So the budget of 200 dollars is far above what any choice needs; the model choice is
about not paying for more than a job uses, not about fitting the budget.

What the documentation means for the design:

- **Proof by quote.** The API's own citations cannot be combined with a fixed JSON
  layout. So every statement and number in a read carries the exact words it came from,
  and plutos checks in code that those words are in the document. A read with a quote
  that is not in the document is rejected.
- **"Not reported" as a value.** A layout may have at most 16 fields that can be empty.
  The read has more than that, so an absent item is the value "not reported", not an
  empty field.
- **Haiku requests stay under 100,000 tokens**, because a longer request costs five
  times as much. News goes in chunks of about 20 items.
- **Dates are checked in code**: the date must lie in the future and the address must be
  on the company's or the institution's own site, or on one of the three distributors
  where companies post their own releases (Business Wire, PR Newswire, GlobeNewswire).
  The search is restricted to these. Copies on other sites do not count. Otherwise the
  result is "not announced".
- **Token counts are recounted** with the API's counter before the first run; current
  models count about 30% more tokens for the same text than older estimates assume.

### The test that decides (about 20 dollars, part of step 5)

- **Reports**: 20 past reports on all three models. The headline numbers are compared
  with EDGAR's tagged figures; guidance and one-off items are checked by hand on 10.
  Good enough: every quote found in the document, at most 1 of 140 numbers off, all
  hand-checked items right.
- **News**: 300 items labelled by hand, Haiku against Sonnet. Good enough: 95% of links
  right and 90% of true links found.
- **Dates**: 30 lookups with known answers, a third of them not yet announced. Good
  enough: no wrong date, at most 15% unnecessary "not announced".

Thirty clean lookups only show the error rate is below roughly one in ten, so the checks
in code stay on in normal running.

### Pre-test before the budget starts (7 Dec 2026)

The owner asked for a quality test before 17 December. It ran on the subscription, with
the three models as Claude Code agents. That is not the API: no fixed output layout, a
different fetch tool, more overhead. It can show how the models differ, not replace the
test above.

**Dates: done.** 30 lookups (18 with a published date, 12 without), each on Haiku 5.5,
Sonnet 5.5 and Opus 5.5, every answer checked by hand on the organisation's own page.
Record: `checks/results/dates_pretest_2026-12-07.json`.

| | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 |
|---|---|---|---|
| Wrong dates | 0 | 0 | 0 |
| Published date answered "not announced" (of 18) | 1 | 2 | 2 |
| Right date, but read on a copy instead of the organisation's page | 5 | 2 | 1 |

What it shows:

- No model gave a wrong date, and none passed off an estimate from a calendar site as a
  date. On correctness the cheapest model is enough; the starting choice (Haiku) stands.
- The misses come from the pages, not from the models. Two investor sites
  (CrowdStrike, Interactive Brokers) refuse automated fetches; several (FedEx, SpaceX,
  Palantir, Costco) draw their event list by script, so a plain fetch sees nothing.
  FedEx's page states its date and all three models missed it.
- Haiku more often took the date from a copy of the company's release on another site.
  With the rule "the address must be on the company's own site" those five would turn
  into "not announced". Restricting the search to the company's site, as planned, removes
  the copies but not the blocked or script-drawn pages.

Decided by the owner afterwards: a release counts when it is read on one of the three
distributors where companies post their own releases; copies elsewhere do not. Whether
the distributors let automated fetches through is not tested yet; it is part of the paid
test.

**Reports: done on 7 reports.** The latest quarterly report and results announcement of
seven companies, fetched from EDGAR by the owner, each read by all three models with the
answer layout of the reads job. `checks/score_reports.py` checked every quote against
the documents and the headline numbers against EDGAR's tagged figures.

| | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 |
|---|---|---|---|
| Quotes given / not found in the document | 94 / 0 | 98 / 0 | 105 / 0 |
| Headline numbers compared with EDGAR / off | 43 / 0 | 43 / 0 | 43 / 0 |
| Answers that did not fit the layout | 0 | 0 | 0 |

- All three models gave the same value for every headline number of every company, and
  the same "not reported" where a company does not report a line (gross profit at two,
  operating income and research at the broker).
- One number differs from EDGAR for all three: the broker's revenue. The models are
  right; the tag the check script picked is a part of revenue, not the total. The app
  asks for the total tag first; whether that gives the right figure for a financial
  company is to be seen on real data.
- Guidance could be judged on three companies only, because the check script had saved
  the cover sheet instead of the announcement for the other four (fixed in the script,
  not refetched). Where it could be judged, no model stated guidance that is not in the
  document. Haiku listed fewer items (4 against 6 on one company: it left out two minor
  lines); Opus listed the most and split quarter and year into separate items.
- So on the numbers Haiku is level with the others here. Seven reports are too few to
  move the starting choice; it stays Sonnet until the paid test on 20 reports, which
  includes Haiku. A report is 40,000 to 110,000 tokens, and Haiku costs five times as
  much above 100,000, so the saving would be small either way.

**News: done on 116 items.** Real items from EODHD for nine tickers (27 Nov to
7 Dec 2026), in chunks of 25, each chunk on all three models, without EODHD's own ticker
tags. `checks/news_test.py score` lists where the models disagree.

| | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 |
|---|---|---|---|
| Items answered | 116 | 116 | 116 |
| Links set | 51 | 55 | 47 |

- All three agree on 100 of 116 items. The 16 others are borderline cases, not errors
  about which company a piece is on: lists of several stocks, market wraps that name a
  listed company in passing, pieces on chart signals.
- Haiku linked two market wraps to a company that the others left out, and missed the
  second company in a piece about two of them. Sonnet linked five stock lists and
  chart pieces. Opus was the strictest and left out one piece on a company's contract.
- No hand labels exist for the 100 agreed items, so this shows that the models differ
  little, not the share of right links. The starting choice (Haiku) stands; the paid
  test with hand labels decides.
- The task already says to leave out lists of stocks and market wraps; the models
  read that differently at the edges. That is a matter of the task wording, to be
  sharpened with the hand labels of the paid test.

Record: `checks/results/reports_news_pretest_2026-12-07.json`.

## Build order

Every step ends with something that can be opened and judged against the mockup. Each
page is first built on demo data, then switched to real data.

Timing (owner, 7 Dec 2026): the Umbrel arrives during the week of 7 December, the BitBox
is not there yet, and the API budget starts on 17 December. None of the three holds up
the build. Until they are there, each step is built and checked on the development
machine, in demo mode and against recorded sample answers of the sources. What needs the
Umbrel, the wallet or a real key is listed per step under "Checked later" and is caught
up once the thing is there; it does not block the next step.

### Step 0: foundations

- Repository from athena's scaffolding; the mockup files copied in as the design reference.
- App shell: navigation, colours, type, the shared chart parts (line chart with ranges,
  hover and two-point measuring).
- Settings page saving keys to the data directory. System page listing sources and runs.
- The Claude plumbing: one client that records model, usage and cost of every call, and
  a connection test that can be started from the System page.

Owner: start the Bitcoin node sync as soon as the Umbrel runs, it takes days.

Done when: the empty app opens on the development machine, a key typed into Settings
survives a restart, and demo mode shows the shell with sample data.

Checked later: released through the olymp store and installed on the Umbrel; the app
opens there behind the login and a key survives a restart there; one real Claude call
with the plutos key (from 17 December).

### Step 1: net worth and positions

- Collectors: IBKR Flex (daily), EODHD prices and exchange rates (by the refresh setting).
- Matching each IBKR line to a price: by ISIN and held exchange; if that finds nothing,
  the override list, keyed by ISIN and IBKR exchange. The owner's entries are a small
  file in the app's data folder (`<data dir>/listing_overrides.yaml`), never in the
  repository; the repository holds the layout and the sample data's one example
  (`config/listing_overrides.yaml`). Adding a line is the whole work for a new case.
- Overview: net worth, change, performance, ranges, positions list, how it splits.
- Positions page: where the money sits, what moved net worth, paid and worth now, what
  moves together, split by currency and kind.
- Position page: price chart with the owner's buys.

One case is known from the source check: EODHD has no `45C.XETRA` (on 7 Dec 2026 the API
answered 404, Xetra's ticker list did not contain it, and EODHD's own page for it does
not exist), but it has Frankfurt, in euros. Frankfurt trades thinly, so the price
during the day can be a few hours old; the end-of-day value comes from IBKR either way.

Done when: the pages show demo data like the mockup; the collectors pass their tests on
recorded sample answers; the performance rule matches hand-calculated examples.

Checked later (needs the owner's keys in Settings): on every day in IBKR's report,
plutos' stock value is within 0.5% of IBKR's; performance for the whole period matches a
hand calculation from the report; all 11 lines show a price.

### Step 2: Bitcoin

Built against sample answers written by hand in the Electrum server's format, because
there is no node to record from yet; they are replaced by recorded ones once the node
runs. The real check needs the synced node, the Electrum server app and the wallet's
public key.

- Collector for coins received: the wallet's addresses are worked out from its public
  key and asked at the owner's own Electrum server, nowhere else. The public key and the
  addresses are treated like a key: never logged, never in an error or a run result.
- Cost of an arrival: estimated from the day's price, adjustable per arrival. Network
  fees are not tracked.
- Coins sent out of the wallet lower the amount held and count like a sale at that day's
  price, first in first out, as for shares.
- Bitcoin page; Bitcoin in net worth, history and performance.
- Not part of it: a Strike connection (Strike's API cannot list past buys), Lightning,
  the mockup's "next weekly buy" line and its block of network figures.

Done when: on sample data, an adjusted cost survives a restart and moves "paid" and
performance.

Checked later (needs the Umbrel node and the BitBox): the coin amount equals what the
BitBox app shows.

### Step 3: Market

- Tiles: S&P 500, Nasdaq 100, World (the fund), Europe, EUR / USD, gold, silver, Brent,
  Bitcoin in dollars.
- Sectors from the eleven sector funds.
- Rates and inflation for the US and the euro area; US unemployment and consumer mood.

Done when: every tile shows a value with its date, and the latest value of each
statistics series equals the one on the source's own site.

### Step 4: company figures

- EDGAR collector: figures with their history, results announcements, insider filings.
- One list of accepted tags per figure, valid for all companies. It is built from the
  tags companies really use: the check found three different revenue tags among five
  companies, and one company's revenue under none of the three tried.
- A general guard against a wrong match: a tag whose latest period is older than the
  company's latest report is not accepted. (The check matched an Interactive Brokers net
  income tag last used in 2014.)
- Trends show as many quarters as exist; SpaceX has four.
- Position page: key figures in blocks with trend. Labels for sector, country and size;
  the Positions page gets its remaining splits.

Done when: for three companies, the latest quarter's revenue, net income and earnings per
share equal the company's own announcement; every known gap shows "not available".

### Step 5: the Claude jobs

In this order, because each is easier to judge than the next:

1. Dates: "Coming up" on the Overview, the economy calendar, the next report date.
2. News: "News and drivers" on the Overview and position pages, "News that affects
   everything" on Market.
3. Reads: the Reports page and the read, outlook and connections on position pages. The
   last eight quarters are read once at the start to fill "Do they keep their word?".

Each job goes live only after its part of the model test (see "Claude") has passed.

Done when: for five reports the owner has read himself, the read's numbers match EDGAR
and its statements can each be found in the documents it names.

### Step 6: finish

- Watchlist with add-by-ticker.
- Phone layout.
- Backups checked by a restore.

## Decisions

Confirmed by the owner on 7 Dec 2026:

- **Yardstick**: the S&P 500 only; no setting.
- **Claude**: through the API with 200 dollars a month, so "What it costs" on the System
  page shows real cost, as in the mockup, in dollars. The model per job is chosen by
  what the job needs, see "Claude".
- **Phone layout**: gets a design pass on the mockup before step 6.
- **Cash at IBKR is left out of net worth**, as in the mockup.
- **History starts at the first day of the IBKR account**, not on the day plutos starts.
  This replaces the earlier "from today, no backfill", because IBKR delivers the history.
- **Sector tiles are equal in size**; the mockup sized them by weight.

Confirmed by the owner on 7 Dec 2026, after steps 0 to 6 were built on sample data:

- **Date sources**: the organisation's own site, plus Business Wire, PR Newswire and
  GlobeNewswire for company releases. No other copies.
- **Range 1D**: every price fetch stores a point, so 1D shows the real course of the day.
- **US rate**: the Fed's target range, not the rate actually paid.
- **Bitcoin price**: fetched every day, weekends included.
- **Sector and country**: from EDGAR's industry code and company address, through one
  mapping table for all companies. No per-company entries.
- **Company size**: also for lines held outside the US, from the price of the main
  listing in dollars.
- **Balance sheet block**: the tags for the current ratio and for the wider cash and debt
  lines of the mockup are added to the one tag list, as far as companies report them.
- **A read is written when the results announcement appears**, and refreshed when the
  quarterly report follows.
- **Watched companies are treated like held ones**: price, chart, news, key figures,
  the next report date and the reads. Only what needs a purchase stays empty (value,
  profit, dividends, buys in the chart), and they never count into net worth.
- **Back from the mockup**: "What changed since last quarter" and the revenue bars on the
  position page, both taken from the read. Insider amounts and the euro effect per news
  item stay out.
- **The built app is the design reference from now on**; the mockup is not updated.
- **No public demo.** Demo mode stays for development and tests.
- **The repository is public and holds nothing of the owner's**: no key, no account
  number, no real amount and no statement of what the owner holds. (Commits carry the
  owner's address as author, as in the owner's other repositories; that stays.) The sample data keeps its well-known company
  names with invented amounts. Whatever is the owner's (keys, the wallet's public key,
  listing overrides) lives in the app's data folder. The source checks and model tests
  in `checks/` stay on the development machine.
- **Code**: pushed to GitHub, one pull request per step; the owner approves the merges.

Confirmed by the owner on 7 Dec 2026 for step 2 (Bitcoin): built now on sample data and
checked against the node later; the wallet only, read through the Electrum server on the
Umbrel; no Strike connection and no Lightning; network fees are ignored; the cost of an
arrival is the day's price until the owner types in what was paid.

Kept as built: a buy counts from the start of its day and a sale to the end of its day,
dividends after withholding tax; "versus market" from the US fund SPY with dividends
reinvested, in euros; consumer mood shows final monthly values only; earnings per share
show "not available" in the quarter after a financial year ends; news is fetched at 7, 13
and 19 o'clock and shown for 14 days; the cost cap starts at 150 of 200 dollars; the
watchlist looks a ticker up on a click, not while typing.

## Not in this plan

- The Themes page (parked; a copy is in `parked/`).
- Anything that trades, alerts or recommends.
