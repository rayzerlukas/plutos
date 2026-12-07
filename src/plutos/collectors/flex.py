"""IBKR Flex query: positions, trades, dividends, exchange rates and the daily stock value.

The report is asked for in two steps (see "Sources" in `docs/build-plan.md` and
`checks/flex_check.py`): `SendRequest` answers with a reference code, `GetStatement`
with that code answers with the report, or with an error code that means "still being
written, ask again". IBKR allows one request a second and requires a User-Agent.

The token travels in the request's address because IBKR's service takes it nowhere else.
It is never logged (`plutos.common.logging` keeps the HTTP client quiet) and never put
into an error text: every failure is described here in plutos' own words.

Only shares and funds are read (asset category `STK`). The account number and alias in
the report are never stored.
"""

import asyncio
import datetime as dt
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plutos.common.version import app_version
from plutos.db.models import (
    Dividend,
    DividendKind,
    ExchangeRate,
    Instrument,
    Kind,
    Listing,
    NetWorthDay,
    Position,
    Trade,
)
from plutos.errors import JobError
from plutos.runs import RunHandle

BASE_URL = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService"
SOURCE = "ibkr_flex"
BASE_CURRENCY = "EUR"

RETRY_CODES = frozenset({1001, 1004, 1005, 1006, 1007, 1008, 1009, 1018, 1019, 1021})
"""IBKR's codes for "try again shortly"; 1019 is "statement generation in progress"."""
WAIT_SECONDS = 7.0
"""Pause before each request for the report; also keeps to one request a second."""
MAX_ATTEMPTS = 12
SLOW_AFTER_ATTEMPTS = 3
"""A report that needed more tries than this is recorded as a warning."""

Pause = Callable[[float], Awaitable[None]]

DIVIDEND_KINDS = {
    "Dividends": DividendKind.DIVIDEND,
    "Payment In Lieu Of Dividends": DividendKind.IN_LIEU,
    "Withholding Tax": DividendKind.TAX,
}


class FlexError(JobError):
    """The report could not be fetched or read; the text is shown on the System page."""


# --- the report ---


@dataclass(frozen=True)
class Line:
    """One ISIN on one exchange in one currency."""

    isin: str
    exchange: str
    currency: str


@dataclass(frozen=True)
class Security:
    line: Line
    symbol: str
    name: str
    kind: Kind


@dataclass(frozen=True)
class OpenLine:
    line: Line
    report_date: dt.date
    quantity: Decimal
    mark_price: Decimal
    fx_to_eur: Decimal


@dataclass(frozen=True)
class TradeRow:
    transaction_id: str
    line: Line
    trade_date: dt.date
    quantity: Decimal
    price: Decimal
    net_cash: Decimal
    fx_to_eur: Decimal


@dataclass(frozen=True)
class DividendRow:
    transaction_id: str
    isin: str
    day: dt.date
    kind: DividendKind
    currency: str
    amount: Decimal
    fx_to_eur: Decimal


@dataclass
class Report:
    from_date: dt.date | None = None
    to_date: dt.date | None = None
    securities: dict[Line, Security] = field(default_factory=dict)
    positions: list[OpenLine] = field(default_factory=list)
    trades: list[TradeRow] = field(default_factory=list)
    dividends: list[DividendRow] = field(default_factory=list)
    rates: list[tuple[str, dt.date, Decimal]] = field(default_factory=list)
    stock_days: list[tuple[dt.date, Decimal]] = field(default_factory=list)


def _date(text: str | None) -> dt.date | None:
    """`20261204`, or the date part of `20261204;174614`."""
    if not text:
        return None
    try:
        return dt.datetime.strptime(text[:8], "%Y%m%d").date()
    except ValueError:
        return None


def _number(text: str | None) -> Decimal | None:
    if text is None or text.strip() == "":
        return None
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


def _need[T](value: T | None, what: str) -> T:
    if value is None:
        raise FlexError(f"The report has a row without a readable {what}.")
    return value


def _line(row: ET.Element) -> Line | None:
    isin, exchange, currency = row.get("isin"), row.get("listingExchange"), row.get("currency")
    if not isin or not exchange or not currency:
        return None
    return Line(isin, exchange, currency)


def _security(row: ET.Element, line: Line) -> Security:
    symbol = row.get("symbol") or line.isin
    # IBKR marks exchange-traded funds in the sub-category; everything else is a company
    kind = Kind.FUND if (row.get("subCategory") or "").upper() == "ETF" else Kind.COMPANY
    return Security(line, symbol, row.get("description") or symbol, kind)


def parse(data: bytes) -> Report:
    """Read a Flex report. Raises `FlexError` if it is not one plutos can use."""
    if b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data[:4096]:
        raise FlexError("The report is not plain XML.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise FlexError("The report is not readable XML.") from None
    statements = list(root.iter("FlexStatement"))
    if len(statements) != 1:
        raise FlexError(
            f"The report holds {len(statements)} accounts; plutos reads exactly one. "
            "Set the Flex query to a single account."
        )
    statement = statements[0]
    report = Report(_date(statement.get("fromDate")), _date(statement.get("toDate")))

    def note(row: ET.Element) -> Line | None:
        """The row's line, remembered as a security, if the row is about a share or fund."""
        if row.get("assetCategory") != "STK":
            return None
        line = _line(row)
        if line is not None and line not in report.securities:
            report.securities[line] = _security(row, line)
        return line

    for row in statement.iter("SecurityInfo"):
        note(row)

    for row in statement.iter("EquitySummaryByReportDateInBase"):
        if row.get("currency") != BASE_CURRENCY:
            raise FlexError(
                f"The account is kept in {row.get('currency') or 'an unknown currency'}; "
                "plutos needs an account kept in euros."
            )
        day = _need(_date(row.get("reportDate")), "report date")
        report.stock_days.append((day, _need(_number(row.get("stock")), "stock value")))

    for row in statement.iter("OpenPosition"):
        if row.get("levelOfDetail") not in (None, "", "SUMMARY"):
            continue  # single lots repeat the summary row
        line = note(row)
        if line is None:
            continue
        report.positions.append(
            OpenLine(
                line,
                _need(_date(row.get("reportDate")), "report date"),
                _need(_number(row.get("position")), "number of shares"),
                _need(_number(row.get("markPrice")), "price"),
                _need(_number(row.get("fxRateToBase")), "exchange rate"),
            )
        )

    for row in statement.iter("Trade"):
        if row.get("levelOfDetail") not in (None, "", "EXECUTION"):
            continue
        line = note(row)
        if line is None:
            continue  # currency conversions and anything that is not a share or fund
        report.trades.append(
            TradeRow(
                _need(row.get("transactionID"), "transaction id"),
                line,
                _need(_date(row.get("tradeDate")), "trade date"),
                _need(_number(row.get("quantity")), "number of shares"),
                _need(_number(row.get("tradePrice")), "price"),
                _need(_number(row.get("netCash")), "amount"),
                _need(_number(row.get("fxRateToBase")), "exchange rate"),
            )
        )

    for row in statement.iter("CashTransaction"):
        kind = DIVIDEND_KINDS.get(row.get("type") or "")
        isin = row.get("isin")
        if kind is None or not isin or row.get("levelOfDetail") not in (None, "", "DETAIL"):
            continue  # deposits, interest and its tax: cash is not part of net worth
        day = _date(row.get("settleDate")) or _date(row.get("reportDate"))
        report.dividends.append(
            DividendRow(
                _need(row.get("transactionID"), "transaction id"),
                isin,
                _need(day, "date"),
                kind,
                _need(row.get("currency"), "currency"),
                _need(_number(row.get("amount")), "amount"),
                _need(_number(row.get("fxRateToBase")), "exchange rate"),
            )
        )

    currencies = {line.currency for line in report.securities}
    currencies |= {d.currency for d in report.dividends}
    currencies.discard(BASE_CURRENCY)
    for row in statement.iter("ConversionRate"):
        if row.get("toCurrency") != BASE_CURRENCY or row.get("fromCurrency") not in currencies:
            continue
        day, rate = _date(row.get("reportDate")), _number(row.get("rate"))
        if day is not None and rate is not None and rate > 0:
            report.rates.append((row.get("fromCurrency") or "", day, rate))
    return report


# --- fetching ---


def _failure(root: ET.Element) -> tuple[int, str] | None:
    """Error code and IBKR's text, if the answer is a status message that reports one."""
    if root.tag != "FlexStatementResponse":
        return None
    if (root.findtext("Status") or "").strip() == "Success":
        return None
    try:
        code = int((root.findtext("ErrorCode") or "").strip())
    except ValueError:
        code = 0
    return code, (root.findtext("ErrorMessage") or "").strip()


async def _get(http: httpx.AsyncClient, path: str, token: str, q: str, run: RunHandle) -> bytes:
    run.count(requests=1)
    try:
        response = await http.get(
            f"{BASE_URL}/{path}",
            params={"t": token, "q": q, "v": "3"},
            headers={"User-Agent": f"plutos/{app_version()}"},
        )
    except httpx.HTTPError as e:
        # the exception text can hold the address, and the address holds the token
        raise FlexError(f"IBKR could not be reached ({type(e).__name__}).") from None
    if response.status_code != 200:
        raise FlexError(f"IBKR answered with HTTP status {response.status_code}.")
    return response.content


def _refused(code: int, message: str, *secrets: str) -> FlexError:
    for secret in secrets:
        if secret:
            message = message.replace(secret, "…")
    return FlexError(f"IBKR refused the request (code {code}): {message or 'no reason given'}")


async def fetch(
    http: httpx.AsyncClient,
    token: str,
    query_id: str,
    run: RunHandle,
    pause: Pause = asyncio.sleep,
) -> bytes:
    """Ask for the report and wait until IBKR has written it."""
    reference: str | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if attempt > 1:
            await pause(WAIT_SECONDS)
        try:
            root = ET.fromstring(await _get(http, "SendRequest", token, query_id, run))
        except ET.ParseError:
            raise FlexError("IBKR's answer to the request was not readable.") from None
        failure = _failure(root)
        if failure is None:
            reference = (root.findtext("ReferenceCode") or "").strip()
            break
        if failure[0] not in RETRY_CODES:
            raise _refused(*failure, token, query_id)
    if not reference:
        raise FlexError(f"IBKR did not accept the request after {MAX_ATTEMPTS} tries.")

    for attempt in range(1, MAX_ATTEMPTS + 1):
        await pause(WAIT_SECONDS)
        data = await _get(http, "GetStatement", token, reference, run)
        if b"<FlexStatementResponse" in data[:2048]:
            try:
                failure = _failure(ET.fromstring(data))
            except ET.ParseError:
                raise FlexError("IBKR's answer was not readable.") from None
            if failure is not None and failure[0] in RETRY_CODES:
                continue  # 1019: the report is still being written
            if failure is not None:
                raise _refused(*failure, token, query_id)
        if attempt > SLOW_AFTER_ATTEMPTS:
            run.warning = True
        run.count(attempts=attempt)
        return data
    raise FlexError(f"IBKR had not finished the report after {MAX_ATTEMPTS} tries.")


# --- storing ---


async def store(session: AsyncSession, report: Report) -> None:
    """Write a report. Trades, dividends and days are kept for good; the open positions
    are replaced by the report's."""
    by_isin: dict[str, Security] = {}
    for security in report.securities.values():
        by_isin.setdefault(security.line.isin, security)
    for dividend in report.dividends:  # a dividend of something the report does not describe
        by_isin.setdefault(
            dividend.isin,
            Security(Line(dividend.isin, "", dividend.currency), "", dividend.isin, Kind.COMPANY),
        )
    for isin, security in by_isin.items():
        # name and main listing are improved by the price collector: never overwritten here
        await session.execute(
            insert(Instrument)
            .values(isin=isin, name=security.name, kind=security.kind)
            .on_conflict_do_nothing()
        )

    listing_ids: dict[Line, int] = {}
    for line, security in report.securities.items():
        stmt = insert(Listing).values(
            isin=line.isin, exchange=line.exchange, currency=line.currency, symbol=security.symbol
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[Listing.isin, Listing.exchange, Listing.currency],
            set_={"symbol": security.symbol},
        ).returning(Listing.id)
        listing_ids[line] = (await session.execute(stmt)).scalar_one()

    await session.execute(delete(Position))
    for position in report.positions:
        if position.quantity == 0:
            continue
        await session.execute(
            insert(Position).values(
                listing_id=listing_ids[position.line],
                report_date=position.report_date,
                quantity=position.quantity,
                mark_price=position.mark_price,
                fx_to_eur=position.fx_to_eur,
            )
        )

    if report.trades:
        await session.execute(
            insert(Trade)
            .values(
                [
                    {
                        "transaction_id": t.transaction_id,
                        "listing_id": listing_ids[t.line],
                        "trade_date": t.trade_date,
                        "quantity": t.quantity,
                        "price": t.price,
                        "net_cash": t.net_cash,
                        "fx_to_eur": t.fx_to_eur,
                    }
                    for t in report.trades
                ]
            )
            .on_conflict_do_nothing()
        )
    if report.dividends:
        await session.execute(
            insert(Dividend)
            .values(
                [
                    {
                        "transaction_id": d.transaction_id,
                        "isin": d.isin,
                        "day": d.day,
                        "kind": d.kind,
                        "currency": d.currency,
                        "amount": d.amount,
                        "fx_to_eur": d.fx_to_eur,
                    }
                    for d in report.dividends
                ]
            )
            .on_conflict_do_nothing()
        )

    rates = {(currency, day): rate for currency, day, rate in report.rates}
    for start in range(0, len(rates), 1000):
        chunk = list(rates.items())[start : start + 1000]
        stmt = insert(ExchangeRate).values(
            [
                {"currency": currency, "day": day, "eur_per_unit": rate, "source": SOURCE}
                for (currency, day), rate in chunk
            ]
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[ExchangeRate.currency, ExchangeRate.day],
                set_={"eur_per_unit": stmt.excluded.eur_per_unit, "source": SOURCE},
            )
        )

    days = dict(report.stock_days)
    if days:
        stmt = insert(NetWorthDay).values([{"day": d, "stocks": v} for d, v in days.items()])
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[NetWorthDay.day], set_={"stocks": stmt.excluded.stocks}
            )
        )
    await session.commit()


def summary(report: Report) -> str:
    """The run's line on the System page."""
    held = sum(1 for p in report.positions if p.quantity != 0)
    parts = [f"{held} position{'' if held == 1 else 's'} read"]
    if report.to_date:
        parts.append(f"report up to {report.to_date.day} {report.to_date:%b %Y}")
    return ", ".join(parts)
