"""SEC EDGAR: company figures and filings (`checks/edgar_check.txt`).

What a run does, for every company held or watched:

1. **Number.** The company's EDGAR number is looked up once, by the ticker of its main
   listing in EDGAR's list of companies, and kept on the instrument.
2. **Filings.** From the company's list of filings: results announcements (form 8-K with
   item 2.02) with the time they came out, reports (10-Q, 10-K, 20-F, 40-F) and insider
   filings (form 4). For the newest results announcements the file of the announcement
   itself (exhibit 99) is looked up in the filing's index, once per filing.
3. **Figures.** From the company's tagged figures, by the rules below, as single
   quarters. A company's figures are replaced as a whole by each run.

How a figure is found, the same way for every company:

- **One list of accepted tags per figure** (`FIGURES`), in the order they are tried. It
  holds the tags the source check found in use. A figure a company reports under another
  tag is not there: "Not available", never a guess.
- **The guard.** A tag whose latest period ended before the company's latest report is
  not accepted: the company stopped using it. The next tag of the list is tried.
- **Single quarters** (`plutos.rules.single_quarters`). A sum since the start of the
  year becomes a quarter by subtraction. Earnings per share and an average number of
  shares are only taken where the company reported the quarter itself. A value at a
  point in time (cash, debt) is taken on the last day of a quarter.
- A company that reports no single quarters (yearly reports only) gets no figures.

EDGAR wants every request to say who asks (a contact address in the `User-Agent`). The
address is typed into Settings and read at run time. It goes into that one header and
nowhere else: not into a request's address, an error, a run's result or a log.
"""

import datetime as dt
import html.parser
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

import httpx
from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos import labels, rules
from plutos.collectors import stats
from plutos.db.models import (
    CompanyFigure,
    Filing,
    FilingKind,
    Instrument,
    Kind,
    Listing,
    Position,
    Watched,
)
from plutos.errors import JobError
from plutos.rules import Reported

SOURCE = "sec_edgar"

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{number}/{folder}/index.json"
DOCUMENT_URL = "https://www.sec.gov/Archives/edgar/data/{number}/{folder}/{name}"

PAUSE_SECONDS = 0.25
"""Waited after every request: at most four a second. EDGAR allows ten."""
EXHIBITS_PER_RUN = 8
"""For how many of a company's newest results announcements the announcement's file is
looked up: the eight quarters the pages show."""
COVER_DAYS = 100
"""A number from a report's cover page belongs to the quarter that ended at most this
many days before the cover's date."""

RESULTS_FORM = "8-K"
RESULTS_ITEM = "2.02"
REPORT_FORMS = ("10-Q", "10-K", "20-F", "40-F")
INSIDER_FORM = "4"


class EdgarError(JobError):
    """EDGAR could not be asked or refused; the text is shown on the System page."""


class Refused(EdgarError):
    """EDGAR turned the request away. Asking on would make it worse: the run stops."""


# --- the list of accepted tags ---


class Shape(StrEnum):
    """What kind of value a tag holds, which decides how a quarter is taken from it."""

    SUM = "sum"  # adds up over a period: a sum to date less the one before is a quarter
    AVERAGE = "average"  # per share, or an average: only as reported for the quarter
    BALANCE = "balance"  # at a point in time: on the quarter's last day
    COVER = "cover"  # at the date on a report's cover page, some weeks after the quarter


@dataclass(frozen=True)
class Tag:
    rules: str
    """The rule set the tag belongs to: `us-gaap`, `ifrs-full` or `dei`."""
    name: str
    shape: Shape

    @property
    def id(self) -> str:
        return f"{self.rules}:{self.name}"


def _tags(shape: Shape, *ids: str) -> tuple[Tag, ...]:
    return tuple(Tag(i.split(":")[0], i.split(":")[1], shape) for i in ids)


FIGURES: dict[str, tuple[Tag, ...]] = {
    "revenue": _tags(
        Shape.SUM,
        "us-gaap:Revenues",
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        "ifrs-full:Revenue",
    ),
    "gross_profit": _tags(Shape.SUM, "us-gaap:GrossProfit", "ifrs-full:GrossProfit"),
    "operating_income": _tags(
        Shape.SUM, "us-gaap:OperatingIncomeLoss", "ifrs-full:ProfitLossFromOperatingActivities"
    ),
    "net_income": _tags(Shape.SUM, "us-gaap:NetIncomeLoss", "ifrs-full:ProfitLoss"),
    "eps": _tags(
        Shape.AVERAGE,
        "us-gaap:EarningsPerShareDiluted",
        "ifrs-full:DilutedEarningsLossPerShare",
    ),
    "operating_cash_flow": _tags(
        Shape.SUM,
        "us-gaap:NetCashProvidedByUsedInOperatingActivities",
        "ifrs-full:CashFlowsFromUsedInOperatingActivities",
    ),
    "capital_spending": _tags(
        Shape.SUM,
        "us-gaap:PaymentsToAcquirePropertyPlantAndEquipment",
        "us-gaap:PaymentsToAcquireProductiveAssets",
        "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    ),
    "research": _tags(
        Shape.SUM,
        "us-gaap:ResearchAndDevelopmentExpense",
        "ifrs-full:ResearchAndDevelopmentExpense",
    ),
    "stock_pay": _tags(Shape.SUM, "us-gaap:ShareBasedCompensation"),
    "shares": (
        *_tags(Shape.COVER, "dei:EntityCommonStockSharesOutstanding"),
        *_tags(Shape.AVERAGE, "us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding"),
    ),
    "cash": _tags(
        Shape.BALANCE,
        "us-gaap:CashAndCashEquivalentsAtCarryingValue",
        "ifrs-full:CashAndCashEquivalents",
    ),
    "cash_and_investments": _tags(
        Shape.BALANCE, "us-gaap:CashCashEquivalentsAndShortTermInvestments"
    ),
    "short_term_investments": _tags(
        Shape.BALANCE,
        "us-gaap:ShortTermInvestments",
        "us-gaap:MarketableSecuritiesCurrent",
        "us-gaap:AvailableForSaleSecuritiesDebtSecuritiesCurrent",
    ),
    "debt": _tags(
        Shape.BALANCE,
        "us-gaap:DebtLongtermAndShorttermCombinedAmount",
        "us-gaap:LongTermDebt",
        "us-gaap:LongTermDebtNoncurrent",
    ),
    "current_assets": _tags(Shape.BALANCE, "us-gaap:AssetsCurrent", "ifrs-full:CurrentAssets"),
    "current_liabilities": _tags(
        Shape.BALANCE, "us-gaap:LiabilitiesCurrent", "ifrs-full:CurrentLiabilities"
    ),
    "buybacks": _tags(Shape.SUM, "us-gaap:PaymentsForRepurchaseOfCommonStock"),
    "dividends_paid": _tags(
        Shape.SUM,
        "us-gaap:PaymentsOfDividends",
        "us-gaap:PaymentsOfDividendsCommonStock",
        "ifrs-full:DividendsPaidClassifiedAsFinancingActivities",
    ),
    "orders_signed": _tags(Shape.BALANCE, "us-gaap:RevenueRemainingPerformanceObligation"),
}
"""The accepted tags of every figure, valid for all companies, in the order they are
tried. Built from the tags the source check found in use (`checks/edgar_check.txt`, kept
on the development machine); a tag the check tried and found with nobody is not here.
Where a company uses two of a figure's tags, the first is the wider one (all revenue
before revenue from contracts with customers;
all debt in one line before long-term debt with and then without the part due within a
year). The balance sheet tags added in step 7 (cash with short-term investments, all
debt in one line, current assets and liabilities) are not from that check: they are the
standard names of these lines, and a company that does not use them has no such figure."""

PER_SHARE = ("eps",)
COUNTS = ("shares",)

_MONEY = re.compile(r"^[A-Z]{3}$")
_MONEY_PER_SHARE = re.compile(r"^[A-Z]{3}/shares$")


def _unit_fits(figure: str, unit: str) -> bool:
    if figure in PER_SHARE:
        return bool(_MONEY_PER_SHARE.match(unit))
    if figure in COUNTS:
        return unit == "shares"
    return bool(_MONEY.match(unit))


# --- reading EDGAR's answers ---


def _date(value: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        return None


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def company_numbers(body: Any) -> dict[str, str]:
    """EDGAR's list of companies: ticker to the ten-digit company number."""
    out: dict[str, str] = {}
    for row in body.values() if isinstance(body, dict) else []:
        if not isinstance(row, dict):
            continue
        ticker, number = row.get("ticker"), row.get("cik_str")
        if isinstance(ticker, str) and isinstance(number, int) and not isinstance(number, bool):
            out.setdefault(ticker.upper(), f"{number:010d}")
    return out


@dataclass(frozen=True)
class Filed:
    """One filing of a company's list that plutos keeps."""

    accession: str
    kind: FilingKind
    form: str
    filed: dt.date
    accepted_at: dt.datetime | None
    period: dt.date | None
    document: str | None


def _kind(form: str, items: str) -> FilingKind | None:
    if form == RESULTS_FORM and RESULTS_ITEM in [i.strip() for i in items.split(",")]:
        return FilingKind.RESULTS
    if form in REPORT_FORMS:
        return FilingKind.REPORT
    if form == INSIDER_FORM:
        return FilingKind.INSIDER
    return None


def _moment(value: Any) -> dt.datetime | None:
    try:
        moment = dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)


_ACCESSION = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_FILE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def filings(body: Any) -> list[Filed]:
    """The results announcements, reports and insider filings in a company's list of
    recent filings, newest first as EDGAR lists them."""
    recent = body.get("filings", {}).get("recent") if isinstance(body, dict) else None
    if not isinstance(recent, dict):
        raise EdgarError("SEC EDGAR's list of filings was not readable.")

    def column(name: str) -> list[Any]:
        values = recent.get(name)
        return values if isinstance(values, list) else []

    numbers = column("accessionNumber")
    out: list[Filed] = []
    columns = [
        column(name) for name in ("form", "items", "filingDate", "acceptanceDateTime", "reportDate")
    ]
    documents = column("primaryDocument")
    for i, accession in enumerate(numbers):
        form, items, filed_on, accepted, period = (
            str(c[i]) if i < len(c) and c[i] is not None else "" for c in columns
        )
        kind = _kind(form, items)
        filed = _date(filed_on)
        if kind is None or filed is None or not _ACCESSION.match(str(accession)):
            continue
        document = str(documents[i]) if i < len(documents) and documents[i] else ""
        out.append(
            Filed(
                accession=str(accession),
                kind=kind,
                form=form,
                filed=filed,
                accepted_at=_moment(accepted),
                period=_date(period),
                document=document if _FILE_NAME.match(document) else None,
            )
        )
    return out


def latest_report(found: Iterable[Filed]) -> dt.date | None:
    """The last day the company's latest report covers; None if it has filed none."""
    days = [f.period for f in found if f.kind is FilingKind.REPORT and f.period]
    return max(days, default=None)


_EXHIBIT_99 = re.compile(r"ex[-_]?99")


def exhibit(body: Any, document: str | None) -> str | None:
    """The file of the announcement in the index of a results filing: the first exhibit
    99, else the first page that is not the filing's own form."""
    items = body.get("directory", {}).get("item") if isinstance(body, dict) else None
    names = sorted(
        str(item.get("name"))
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
    )
    pages = [n for n in names if n.lower().endswith((".htm", ".html")) and _FILE_NAME.match(n)]
    marked = [n for n in pages if _EXHIBIT_99.search(n.lower())]
    others = [n for n in pages if n != document and "index" not in n.lower()]
    return next(iter(marked or others), None)


@dataclass(frozen=True)
class Value:
    """One figure of one quarter."""

    figure: str
    start: dt.date | None
    end: dt.date
    value: Decimal
    unit: str
    tag: str
    filed: dt.date
    subtracted: bool = False


@dataclass(frozen=True)
class _Fact:
    start: dt.date | None
    end: dt.date
    value: Decimal
    filed: dt.date


def _facts(body: dict[str, Any], figure: str, tag: Tag) -> tuple[str, list[_Fact]] | None:
    """What the company reported under a tag, in the unit it reported last."""
    try:
        units = body["facts"][tag.rules][tag.name]["units"]
    except (KeyError, TypeError):
        return None
    best: tuple[dt.date, str, list[_Fact]] | None = None
    for unit, rows in units.items() if isinstance(units, dict) else []:
        if not _unit_fits(figure, unit) or not isinstance(rows, list):
            continue
        facts: list[_Fact] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            end, value, filed = _date(row.get("end")), _number(row.get("val")), row.get("filed")
            filed_on = _date(filed)
            if end is None or value is None or filed_on is None:
                continue
            start = _date(row.get("start")) if "start" in row else None
            facts.append(_Fact(start, end, value, filed_on))
        if facts:
            newest = max(f.end for f in facts)
            if best is None or newest > best[0]:
                best = (newest, unit, facts)
    return (best[1], best[2]) if best else None


def _newest(facts: Iterable[_Fact]) -> dict[dt.date, _Fact]:
    """Per day, the value as it was filed last."""
    out: dict[dt.date, _Fact] = {}
    for fact in facts:
        have = out.get(fact.end)
        if have is None or fact.filed >= have.filed:
            out[fact.end] = fact
    return out


def figures(body: Any, report: dt.date | None) -> list[Value]:
    """The figures of a company's tagged values, as single quarters. `report` is the last
    day its latest report covers (`latest_report`); without a report there is nothing."""
    if report is None or not isinstance(body, dict):
        return []
    accepted: dict[str, tuple[Tag, str, list[_Fact]]] = {}
    for figure, tags in FIGURES.items():
        for tag in tags:
            found = _facts(body, figure, tag)
            if found is None:
                continue
            unit, facts = found
            if max(f.end for f in facts) < report:
                continue  # the guard: the company stopped using this tag
            accepted[figure] = (tag, unit, facts)
            break

    out: list[Value] = []
    quarter_ends: set[dt.date] = set()
    for figure, (tag, unit, facts) in accepted.items():
        if tag.shape not in (Shape.SUM, Shape.AVERAGE):
            continue
        periods = [Reported(f.start, f.end, f.value, f.filed) for f in facts if f.start]
        for q in rules.single_quarters(periods, sums=tag.shape is Shape.SUM):
            quarter_ends.add(q.end)
            out.append(Value(figure, q.start, q.end, q.value, unit, tag.id, q.filed, q.subtracted))

    ends = sorted(quarter_ends)
    for figure, (tag, unit, facts) in accepted.items():
        days = _newest(f for f in facts if f.start is None)
        if tag.shape is Shape.BALANCE:
            for end in ends:
                if fact := days.get(end):
                    out.append(Value(figure, None, end, fact.value, unit, tag.id, fact.filed))
        elif tag.shape is Shape.COVER:
            # the newest cover date after each quarter's end, before the next quarter ends
            for i, end in enumerate(ends):
                until = min(
                    end + dt.timedelta(days=COVER_DAYS),
                    ends[i + 1] if i + 1 < len(ends) else dt.date.max,
                )
                covers = [day for day in days if end < day <= until]
                if covers:
                    fact = days[max(covers)]
                    out.append(Value(figure, None, end, fact.value, unit, tag.id, fact.filed))
    return sorted(out, key=lambda v: (v.figure, v.end))


def _host(address: Any) -> str | None:
    """The host of an address as EDGAR writes it: `https://www.example.com/ir` is
    `example.com`."""
    if not isinstance(address, str):
        return None
    host = re.sub(r"^[a-z]+://", "", address.strip().lower()).split("/", 1)[0]
    host = host.removeprefix("www.")
    return host if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host) else None


def websites(body: Any) -> str | None:
    """The company's own sites from its submissions answer (`website` and
    `investorWebsite`), hosts only and joined by commas; None if EDGAR names none."""
    if not isinstance(body, dict):
        return None
    hosts: list[str] = []
    for key in ("website", "investorWebsite"):
        host = _host(body.get(key))
        if host and host not in hosts:
            hosts.append(host)
    return ",".join(hosts) or None


def industry(body: Any) -> str | None:
    """The company's industry code (SIC) from its submissions answer, four digits; None
    if EDGAR names none."""
    code = body.get("sic") if isinstance(body, dict) else None
    code = str(code).strip() if isinstance(code, str | int) else ""
    return code.zfill(4) if code.isdigit() and 0 < len(code) <= 4 else None


def address_code(body: Any) -> str | None:
    """EDGAR's code for the state or country of the company's business address from its
    submissions answer ("CA", "F5"); None if EDGAR names none."""
    addresses = body.get("addresses") if isinstance(body, dict) else None
    business = addresses.get("business") if isinstance(addresses, dict) else None
    code = business.get("stateOrCountry") if isinstance(business, dict) else None
    code = code.strip().upper() if isinstance(code, str) else ""
    return code if re.fullmatch(r"[A-Z0-9]{2}", code) else None


@dataclass(frozen=True)
class About:
    """What the submissions answer says about a company."""

    filings: list[Filed]
    sites: str | None
    industry_code: str | None
    address_code: str | None


def about(body: Any) -> About:
    return About(filings(body), websites(body), industry(body), address_code(body))


class _Text(html.parser.HTMLParser):
    """A filing's page as readable text: one line per block or table row, cells
    separated by " | ". Scripts, styles and the hidden tagging header are left out."""

    BLOCK = frozenset(
        {"p", "div", "tr", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "title"}
    )
    SKIP = frozenset({"script", "style", "ix:header", "head"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(data)


def to_text(page: str) -> str:
    """The text of a filing's HTML page, as a reader sees it."""
    parser = _Text()
    parser.feed(page)
    parser.close()
    lines: list[str] = []
    for line in "".join(parser.out).replace("\xa0", " ").split("\n"):
        line = re.sub(r"[ \t]+", " ", line)
        line = re.sub(r"(\| )+\|", "|", line).strip(" |")
        if line:
            lines.append(line)
    return "\n".join(lines)


# --- asking EDGAR ---

_PRINTABLE = re.compile(r"^[\x20-\x7e]+$")


class Client:
    def __init__(
        self,
        http: httpx.AsyncClient,
        contact: str,
        count: Callable[[], None],
        pause: Callable[[float], Awaitable[None]],
        base: str | None = None,
    ) -> None:
        contact = contact.strip()
        if not _PRINTABLE.match(contact):
            raise EdgarError(
                "The SEC contact in Settings cannot be sent as it is: "
                "plain letters, digits and signs only."
            )
        self._http = http
        self._headers = {
            "User-Agent": f"plutos personal project {contact}",
            "Accept-Encoding": "gzip, deflate",
        }
        self._count = count
        self._pause = pause
        self._base = base

    async def _ask(self, url: str) -> httpx.Response | None:
        """The answer, or None if EDGAR has nothing under this address (404)."""
        self._count()
        try:
            response = await self._http.get(stats.address(self._base, url), headers=self._headers)
        except httpx.HTTPError as e:
            raise EdgarError(f"SEC EDGAR could not be reached ({type(e).__name__}).") from None
        finally:
            await self._pause(PAUSE_SECONDS)
        if response.status_code == 404:
            return None
        if response.status_code == 403:
            raise Refused(
                "SEC EDGAR refused the request (HTTP status 403). "
                "It wants a contact address it accepts; check the SEC contact in Settings."
            )
        if response.status_code == 429:
            raise Refused("SEC EDGAR's request limit is reached (HTTP status 429).")
        if response.status_code != 200:
            raise EdgarError(f"SEC EDGAR answered with HTTP status {response.status_code}.")
        return response

    async def _get(self, url: str) -> Any:
        """The JSON answer, or None if EDGAR has nothing under this address (404)."""
        response = await self._ask(url)
        if response is None:
            return None
        try:
            return response.json()
        except ValueError:
            raise EdgarError("SEC EDGAR's answer was not readable.") from None

    async def company_numbers(self) -> dict[str, str]:
        body = await self._get(TICKERS_URL)
        numbers = company_numbers(body)
        if not numbers:
            raise EdgarError("SEC EDGAR's list of companies was not readable.")
        return numbers

    async def company(self, cik: str) -> About | None:
        """The company's filings, its own sites, its industry code and the code of its
        address; None if EDGAR does not know the number."""
        body = await self._get(SUBMISSIONS_URL.format(cik=cik))
        return None if body is None else about(body)

    async def document(self, cik: str, accession: str, name: str) -> str | None:
        """A document of a filing as plain text; None if EDGAR does not have it."""
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name) or ".." in name:
            return None
        folder = accession.replace("-", "")
        response = await self._ask(DOCUMENT_URL.format(number=int(cik), folder=folder, name=name))
        return None if response is None else to_text(response.text)

    async def facts(self, cik: str) -> Any:
        """The company's tagged values; None if it has none."""
        return await self._get(FACTS_URL.format(cik=cik))

    async def exhibit(self, cik: str, filing: Filed) -> str | None:
        folder = filing.accession.replace("-", "")
        body = await self._get(INDEX_URL.format(number=int(cik), folder=folder))
        return exhibit(body, filing.document)


# --- a run ---


@dataclass
class Outcome:
    checked: list[str] = field(default_factory=list)
    """The companies EDGAR was asked about, by name."""
    new_filings: int = 0
    figures: int = 0
    unknown: list[str] = field(default_factory=list)
    """Companies that are not in EDGAR's list."""
    failed: list[str] = field(default_factory=list)
    """Companies EDGAR could not be asked about in this run."""
    no_label: list[str] = field(default_factory=list)
    """Codes `plutos.labels` does not know, as "industry code 9995": the company's
    sector or country says "Not available" until the code is in the table."""


@dataclass(frozen=True)
class _Company:
    isin: str
    name: str
    ticker: str | None
    cik: str | None


def _ticker(main_symbol: str | None) -> str | None:
    """The ticker of the main listing: `NVDA.US` is `NVDA`."""
    return main_symbol.rsplit(".", 1)[0].upper() if main_symbol else None


async def _companies(session: AsyncSession) -> list[_Company]:
    """Every company held or watched."""
    held = select(Listing.isin).join(Position, Position.listing_id == Listing.id)
    rows = await session.execute(
        select(Instrument)
        .where(
            Instrument.kind == Kind.COMPANY,
            or_(Instrument.isin.in_(held), Instrument.isin.in_(select(Watched.isin))),
        )
        .order_by(Instrument.isin)
    )
    return [_Company(i.isin, i.name, _ticker(i.main_symbol), i.cik) for i in rows.scalars().all()]


async def _store_filings(session: AsyncSession, isin: str, found: list[Filed]) -> int:
    """Add the filings that are not stored yet; says how many were new."""
    new = 0
    for start in range(0, len(found), 1000):
        stmt = (
            insert(Filing)
            .values(
                [
                    {
                        "accession": f.accession,
                        "isin": isin,
                        "kind": f.kind,
                        "form": f.form,
                        "filed": f.filed,
                        "accepted_at": f.accepted_at,
                        "period": f.period,
                        "document": f.document,
                    }
                    for f in found[start : start + 1000]
                ]
            )
            .on_conflict_do_nothing(index_elements=[Filing.accession])
            .returning(Filing.accession)
        )
        new += len((await session.execute(stmt)).all())
    return new


async def _store_figures(session: AsyncSession, isin: str, values: list[Value]) -> None:
    """Replace a company's figures by what EDGAR holds now."""
    await session.execute(delete(CompanyFigure).where(CompanyFigure.isin == isin))
    for start in range(0, len(values), 1000):
        await session.execute(
            insert(CompanyFigure).values(
                [
                    {
                        "isin": isin,
                        "figure": v.figure,
                        "period_end": v.end,
                        "period_start": v.start,
                        "value": v.value,
                        "unit": v.unit,
                        "tag": v.tag,
                        "filed": v.filed,
                        "subtracted": v.subtracted,
                    }
                    for v in values[start : start + 1000]
                ]
            )
        )


async def _collect_company(
    sessions: async_sessionmaker[AsyncSession], client: Client, company: _Company, cik: str
) -> tuple[int, int, list[str]]:
    """Filings, figures and the two codes of one company; says how many filings were
    new, how many values are stored and which codes have no label."""
    answer = await client.company(cik)
    if answer is None:
        raise EdgarError("SEC EDGAR does not know the company's number.")
    found = answer.filings
    values = figures(await client.facts(cik), latest_report(found))
    async with sessions() as session:
        new = await _store_filings(session, company.isin, found)
        await _store_figures(session, company.isin, values)
        paper = await session.get(Instrument, company.isin)
        if paper is not None:
            paper.website = answer.sites
            paper.industry_code = answer.industry_code
            paper.address_code = answer.address_code
        await session.commit()
        waiting = (
            await session.scalars(
                select(Filing.accession)
                .where(
                    Filing.isin == company.isin,
                    Filing.kind == FilingKind.RESULTS,
                    Filing.exhibit.is_(None),
                )
                .order_by(Filing.filed.desc())
            )
        ).all()
    newest = [f for f in found if f.kind is FilingKind.RESULTS][:EXHIBITS_PER_RUN]
    for filing in newest:
        if filing.accession not in waiting:
            continue
        name = await client.exhibit(cik, filing)
        if name:
            async with sessions() as session:
                row = await session.get(Filing, filing.accession)
                if row:
                    row.exhibit = name
                    await session.commit()
    return new, len(values), _no_label(answer)


def _no_label(answer: About) -> list[str]:
    """The codes of a company that the tables of `plutos.labels` do not know."""
    out: list[str] = []
    if answer.industry_code and labels.sector(answer.industry_code) is None:
        out.append(f"industry code {answer.industry_code}")
    if answer.address_code and labels.country(answer.address_code) is None:
        out.append(f"address code {answer.address_code}")
    return out


async def collect(sessions: async_sessionmaker[AsyncSession], client: Client) -> Outcome:
    """Ask EDGAR about every company held or watched. A company that cannot be asked
    does not stop the others; a refusal stops the run."""
    outcome = Outcome()
    async with sessions() as session:
        companies = await _companies(session)
    if any(c.cik is None and c.ticker for c in companies):
        numbers = await client.company_numbers()
        async with sessions() as session:
            for i, company in enumerate(companies):
                cik = numbers.get(company.ticker) if company.ticker and not company.cik else None
                if cik:
                    paper = await session.get(Instrument, company.isin)
                    if paper:
                        paper.cik = cik
                    companies[i] = _Company(company.isin, company.name, company.ticker, cik)
            await session.commit()
    for company in companies:
        if company.cik is None:
            outcome.unknown.append(company.name)
            continue
        try:
            new, stored, no_label = await _collect_company(sessions, client, company, company.cik)
        except Refused:
            raise
        except EdgarError:
            outcome.failed.append(company.name)
            continue
        outcome.checked.append(company.name)
        outcome.new_filings += new
        outcome.figures += stored
        outcome.no_label += [code for code in no_label if code not in outcome.no_label]
    if outcome.failed and not outcome.checked:
        raise EdgarError("SEC EDGAR could not be asked about any company.")
    return outcome


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def summary(outcome: Outcome) -> str:
    """The run's line for the System page: "9 companies checked, 1 new filing"."""
    parts = [
        f"{_count(len(outcome.checked), 'company', 'companies')} checked, "
        f"{_count(outcome.new_filings, 'new filing', 'new filings')}"
    ]
    if outcome.unknown:
        parts.append("not at EDGAR: " + ", ".join(outcome.unknown))
    if outcome.failed:
        parts.append("not reached: " + ", ".join(outcome.failed))
    if outcome.no_label:
        parts.append("no label for: " + ", ".join(outcome.no_label))
    return " · ".join(parts)
