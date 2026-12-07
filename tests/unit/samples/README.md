# Sample answers of the sources

Tests read these files and never call a source.

## IBKR Flex and EODHD: written by hand

In the formats the sources really answer in (section and field names as recorded in
`checks/flex_check.txt` and `checks/eodhd_check.txt`). Every number, the account and
"Musterwerk AG" are made up.

- `flex_report.xml`: an IBKR Flex report (`FlexQueryResponse`) with six open lines:
  one plain US line, CrowdStrike on Xetra (needs the override list), Alphabet on two
  exchanges (one position), a fund in Paris, and Musterwerk AG, which no price source
  knows. One position (Uber) was bought and sold again.
- `flex_send_request.xml`, `flex_in_progress.xml`, `flex_invalid_token.xml`: the status
  answers (`FlexStatementResponse`) of the two-step request.
- `eodhd/`: EODHD answers by endpoint (`search_`, `eod_`, `real_time.json`,
  `commodity_BRENT.json`), read by `FakeEodhd` in `tests/unit/conftest.py`. For the
  Market page: the board's symbols and the eleven sector funds, with the last closes the
  check printed. Gold and silver have no quote, and Brent's feed ends on 1 December,
  three trading days before the others, as the check found.
  `news_<symbol>.json` are news answers in the shape `checks/eodhd_check.txt` and
  `checks/fetch_news.py` show (date, title, content, link, symbols, tags, sentiment),
  with made-up items: one about a sample position, a round-up that names several in
  passing and stands under two symbols, one about a rate decision, and two the collector must
  drop (no address, no readable time).
  For the watchlist: `search_SAP.json` and `search_Microsoft.json` are answers of the
  search by ticker and by name (listings on several exchanges; SAP's also holds one on
  an exchange plutos has no prices for, one without an ISIN and one that is no
  share), `search_<ISIN>.json` the search by ISIN that an add repeats,
  with closes, quotes and news for SAP on Xetra and for Microsoft in the United States
  and on Xetra. The same files answer for the fake EODHD of the Docker tests
  (`tests/e2e/fakes/fake_eodhd.py`).

## SEC EDGAR: written by hand

`edgar/` holds answers in EDGAR's formats, read by `FakeEdgar` in
`tests/unit/conftest.py`: the list of companies (`company_tickers.json`), a company's
filings (`submissions_CIK….json`), its tagged values (`companyfacts_CIK….json`) and the
index of a filing (`index_<accession>.json`). EDGAR was never asked for them: it refuses
a request without a real contact address. The layout follows `checks/edgar_check.py` and
`checks/fetch_reports.py`; the optional `frame` field of a tagged value is left out.
`early_nvda-20261117xex99-1.htm` is a results announcement for a quarter whose report
is not filed yet. `FakeEdgar` does not serve it by itself (the name does not start with
`document_`), so only the tests that put it in see the reads job read an announcement
alone.
The wider balance sheet lines of three samples (`AssetsCurrent` and `LiabilitiesCurrent`
for `0001045810`, `CashCashEquivalentsAndShortTermInvestments` for `0001652044`,
`ShortTermInvestments` with one quarter missing for `0000002488`) are not from that
record either: the check never asked which company uses them.
The `addresses` of a company (street, city, `stateOrCountry`) are not in that record:
their layout follows EDGAR's public description of the answer, and every street is made
up. One company (`0001535527`) has none.

**Every value and every filing in them is made up**, in round numbers that can be checked
by hand. The companies carry the names, tickers and EDGAR numbers of the sample
portfolio's well-known companies, so that each sample has the shape the source check
found for that company (which tags it uses, which it does not, how its periods lie),
not its figures.

| EDGAR number | Shape | What it is for |
|---|---|---|
| `0001045810` (NVDA) | A fiscal year to late January, ten quarters from April 2024 to July 2026, every figure. Revenue under `Revenues`, as the quarter itself and as sums to date, the fourth quarter only inside the year (92,000 and 144,000 million). Cash flows, equipment, pay in shares, buybacks and dividends only as sums to date. Earnings per share without a fourth quarter. The equipment tag `PaymentsToAcquirePropertyPlantAndEquipment` ends in 2019, `PaymentsToAcquireProductiveAssets` is in use. One quarter restated a year later (33,900 to 34,000). Shares from the reports' cover pages. Nine results announcements, the newest (17 Nov 2026) newer than the latest report. | The full case |
| `0001652044` (GOOGL) | Calendar quarters. No gross profit. Shares as the quarter's diluted average. Dividends under a tag that ends in March 2026. Buybacks of zero. One announcement whose filing holds nothing but the form. | Gaps; the guard on a tag given up some months ago |
| `0001535527` (CRWD) | Revenue under `RevenueFromContractWithCustomerIncludingAssessedTax`, which is not in the list (which tag CrowdStrike really uses is not known: the check tried three and found none). A loss from operations. | A figure under no accepted tag |
| `0000002488` (AMD) | `Revenues` until 2017, `RevenueFromContractWithCustomerExcludingAssessedTax` since. | The guard, then the next tag of the list |
| `0001381197` (IBKR) | Net income under a tag last used for 2014, buybacks for 2010. No gross profit, operating income, equipment, research or debt. A dividends value over one month. | The guard; the broker's known gaps |
| `0001046179` (TSM) | Reports by the year (20-F), in `ifrs-full` tags and TWD, the figures ending a year before the latest report. Announcements as 6-K. | A company without quarters |
| `0002130357` (ANT) | Listed in November 2026: only the fee tags of its registration, no report, an 8-K about something else, five insider filings. | A company without tagged figures |
| `0001181412` (SPCX) | Two quarterly reports: the second and third quarter of 2026 and of 2025 next to them. Cash flows as sums of six and nine months only. | Four quarters that do not follow each other |

`document_nvda-20260826xex99-1.htm` and `document_nvda-20260726.htm` are a results
announcement and a quarterly report, written by hand with made-up figures and
wording. The reads job is tested on them: a read must quote words that stand in these
two documents.

## Electrum server: made up

`electrum/answers.json` holds what an Electrum server answers to the three requests the
wallet check sends (`blockchain.scripthash.get_history`, `blockchain.transaction.get`,
`blockchain.block.header`), by request and by what was asked for, in the protocol's own
format. `FakeElectrum` in `tests/unit/conftest.py` reads it, and so does the fake server
of the Docker tests (`tests/e2e/fakes/fake_electrum.py`).

No server was asked for them. The wallet is the published test wallet of BIP 84 (the
words "abandon … about"), whose public key is printed in that standard and is nobody's.
**Every transaction and every block in the file is made up and is not on the block
chain**: round amounts, senders that are the hash of a sentence, block headers of which
only the time means anything. A transaction cannot be typed by hand, because its id is
the hash of its bytes, so the list is written by hand in `electrum/make_samples.py`
(with a table of what the wallet check must find) and that script puts it into the
protocol's format.

They are to be replaced by answers recorded from a real Electrum server **for the same
published test key**, once the owner's server can be asked. Answers for the owner's own
wallet never go into this repository: they would hold its addresses and amounts.

## Statistics offices: recorded

`statistics/` holds one real answer of each office, fetched by hand on 7 December 2026
(00:52 to 01:45 UTC) with the request the collector sends, and kept as it came. The
offices are public and need no key; nothing but the request went out.

| File | Office and request | Newest value |
|---|---|---|
| `ny_fed_effr.json` | New York Fed, effective federal funds rate since 1 Oct 2023 | 3.89% on 3 Dec 2026 |
| `bls_timeseries.json` | US labour statistics office, series `CUUR0000SA0` and `LNS14000000`, 2022 to 2026 | index 337.511 for Oct 2026; 4.0% for Nov 2026 |
| `umich_tbmics.csv` | University of Michigan, index of consumer sentiment | 51.5 for Nov 2026 |
| `ecb_deposit_facility.csv` | ECB, deposit facility rate since 1 Oct 2023 | 2.5% on 7 Dec 2026 |
| `eurostat_prc_hicp_minr.json` | Eurostat, `prc_hicp_minr`, euro area, annual rate, all items, since Oct 2023 | 3.7% for Nov 2026 (estimate) |

In the labour office's answer October 2025 is a dash: the month was never published.
