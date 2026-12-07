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
