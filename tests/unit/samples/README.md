# Sample answers of the sources

Written by hand in the formats the sources really answer in (section and field names as
recorded in `checks/flex_check.txt` and `checks/eodhd_check.txt`). Every number, the
account and "Musterwerk AG" are made up. Tests read these files and never call a source.

- `flex_report.xml`: an IBKR Flex report (`FlexQueryResponse`) with six open lines:
  one plain US line, CrowdStrike on Xetra (needs the override list), Alphabet on two
  exchanges (one position), a fund in Paris, and Musterwerk AG, which no price source
  knows. One position (Uber) was bought and sold again.
- `flex_send_request.xml`, `flex_in_progress.xml`, `flex_invalid_token.xml`: the status
  answers (`FlexStatementResponse`) of the two-step request.
- `eodhd/`: EODHD answers by endpoint, see `tests/unit/eodhd_samples.py`.
