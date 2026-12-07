"""Database models.

- Step 0: `runs` (every collector and pipeline run; also the job queue) and `settings`
  (non-secret settings chosen on the Settings page).
- Step 1: what the IBKR Flex report and EODHD deliver. `instruments` (one row per ISIN)
  with their `listings`, `trades`, `dividends` and `positions` as IBKR reports them,
  `prices` (daily closes), `quotes` (the latest quote), `exchange_rates` and
  `net_worth_days` (IBKR's own daily stock value in euros).
- Step 3: `statistics` (the rate, price, unemployment and mood series of the statistics
  offices). The Market board and the sectors are more symbols in `prices` and `quotes`.
- Step 5: what the Claude jobs work on and deliver. `dates` (the next report date of a
  company and the next date of an economy event, with where it was found), `news` (the
  items as EODHD delivered them, with what the news job decided) and `news_links` (the
  positions an item is really about), `reads` (one fixed-layout read per company and
  quarter), `filing_texts` (the documents a read was written from) and `claude_batches`
  (requests waiting at the Batch API). `instruments` holds the company's own site.
- Step 4: what SEC EDGAR delivers. `company_figures` (one value per company, figure and
  quarter, with the tag and the filing it came from) and `filings` (results
  announcements, reports and insider filings). `instruments` holds the EDGAR number.
- Step 6: `watchlist` (what the owner watches without holding it).
- Step 2 (built after step 7): `bitcoin_moves` (what the wallet check read from the
  owner's Electrum server: coins that arrived and coins that were sent out, with what
  they were worth that day and, for an arrival, the cost the owner typed in). Bitcoin
  itself is one row in `instruments` (`BITCOIN_ID`), so news can be filed under it.

Secrets are not in the database: they live in the data directory (`plutos.secrets`).
Money columns are exact decimals; the rules (`plutos.rules`) compute in floats for display.
"""

import datetime as dt
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

JsonValue = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _str_enum(enum: type[StrEnum]) -> Enum:
    """Store enums as plain strings (no native Postgres enum types to migrate)."""
    return Enum(
        enum,
        native_enum=False,
        length=16,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )


class RunStatus(StrEnum):
    QUEUED = "queued"  # waiting for the worker
    RUNNING = "running"
    OK = "ok"
    WARNING = "warning"  # finished, but slow, retried or incomplete
    FAILED = "failed"


FINISHED = (RunStatus.OK, RunStatus.WARNING, RunStatus.FAILED)


class Run(Base):
    """One run of a collector or pipeline job. The System page reads only this table.

    A row is also the queue entry: the web process inserts it as `queued`, the worker
    claims it, runs the job and writes the outcome.
    """

    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_status", "status"),
        Index("ix_runs_queued_at", "queued_at"),
        Index("ix_runs_source_queued_at", "source", "queued_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    job: Mapped[str] = mapped_column(String(64))
    """Which job ran, e.g. `claude_connection_test` (see `plutos.jobs`)."""
    source: Mapped[str | None] = mapped_column(String(32))
    """The source the run talked to (an id from `plutos.sources`), if any."""
    detail: Mapped[str | None] = mapped_column(String(128))
    """What the run was about, where a job runs for many things (e.g. a company)."""
    status: Mapped[RunStatus] = mapped_column(_str_enum(RunStatus))
    queued_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(Text)
    """One line for the System page: what the run delivered."""
    error: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(64))
    """The Claude model, for runs that called Claude."""
    usage: Mapped[dict[str, Any]] = mapped_column(JsonValue, default=dict)
    """Counters: `requests` to the source; for Claude also the token counts."""
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    """Claude cost of the run in US dollars at list prices; null for runs without Claude."""

    @property
    def duration(self) -> dt.timedelta | None:
        if self.started_at is None or self.finished_at is None:
            return None
        return self.finished_at - self.started_at


class Setting(Base):
    """A non-secret setting from the Settings page, one row per key."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JsonValue)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# --- step 1: positions and prices ---

Amount = Numeric(20, 6)
"""Shares, prices and money in a listing's currency."""
Rate = Numeric(20, 10)
"""Euros for one unit of a currency."""


class Kind(StrEnum):
    """What a position is. Code may branch on this, never on a ticker."""

    COMPANY = "company"
    FUND = "fund"
    BITCOIN = "bitcoin"


BITCOIN_ID = "BTC"
"""What Bitcoin goes by where a company goes by its ISIN: in `instruments`, in the news
links and in the address of its page."""


class Instrument(Base):
    """Everything held under one ISIN is one position."""

    __tablename__ = "instruments"

    isin: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    kind: Mapped[Kind] = mapped_column(_str_enum(Kind))
    main_symbol: Mapped[str | None] = mapped_column(String(32))
    """The main (US) listing at EODHD, found by ISIN, e.g. `NVDA.US`; null if there is none."""
    main_currency: Mapped[str | None] = mapped_column(String(3))
    cik: Mapped[str | None] = mapped_column(String(10))
    """The company's number at SEC EDGAR, ten digits; null for a fund and until the
    main listing's ticker is found in EDGAR's list."""
    website: Mapped[str | None] = mapped_column(String(128))
    """The company's own site as SEC EDGAR names it, host only (`example.com`); the
    dates job searches there and nowhere else. Null where EDGAR names none."""
    industry_code: Mapped[str | None] = mapped_column(String(4))
    """The company's industry code (SIC) as SEC EDGAR names it, e.g. `3674`.
    `plutos.labels` turns it into the sector."""
    address_code: Mapped[str | None] = mapped_column(String(2))
    """EDGAR's code for the state or country of the company's business address, e.g.
    `CA` or `F5`. `plutos.labels` turns it into the country."""


class Listing(Base):
    """One exchange an ISIN is or was held on, as IBKR names it."""

    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("isin", "exchange", "currency"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    isin: Mapped[str] = mapped_column(ForeignKey("instruments.isin"))
    exchange: Mapped[str] = mapped_column(String(16))
    """IBKR's code of the listing exchange, e.g. `IBIS` for Xetra."""
    symbol: Mapped[str] = mapped_column(String(32))
    """IBKR's symbol on that exchange."""
    currency: Mapped[str] = mapped_column(String(3))
    price_symbol: Mapped[str | None] = mapped_column(String(32))
    """The EODHD listing the price is taken from; null means "no price"."""
    price_from: Mapped[str | None] = mapped_column(String(16))
    """How `price_symbol` was found: `isin` (ISIN and exchange) or `override` (the list)."""


class Watched(Base):
    """Something the owner watches without holding it: one listing of an instrument,
    priced like a held one. It never counts into net worth."""

    __tablename__ = "watchlist"

    isin: Mapped[str] = mapped_column(ForeignKey("instruments.isin"), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32))
    """The EODHD listing the owner picked, e.g. `SAP.XETRA`."""
    exchange: Mapped[str] = mapped_column(String(16))
    """EODHD's code of that listing's exchange, e.g. `XETRA`."""
    currency: Mapped[str] = mapped_column(String(3))
    added_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Trade(Base):
    """A share trade as IBKR reports it."""

    __tablename__ = "trades"
    __table_args__ = (Index("ix_trades_listing_id_trade_date", "listing_id", "trade_date"),)

    transaction_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"))
    trade_date: Mapped[dt.date] = mapped_column(Date)
    quantity: Mapped[Decimal] = mapped_column(Amount)
    """Shares: positive for a buy, negative for a sell."""
    price: Mapped[Decimal] = mapped_column(Amount)
    net_cash: Mapped[Decimal] = mapped_column(Amount)
    """What the trade moved in the listing's currency, fees included: negative for a buy."""
    fx_to_eur: Mapped[Decimal] = mapped_column(Rate)
    """IBKR's exchange rate of the trade: euros for one unit of the currency."""


class DividendKind(StrEnum):
    DIVIDEND = "dividend"
    IN_LIEU = "in_lieu"  # payment in lieu of a dividend
    TAX = "tax"  # withholding tax (negative) or its refund


class Dividend(Base):
    """A dividend payment or the tax withheld from it, as IBKR reports it."""

    __tablename__ = "dividends"

    transaction_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    isin: Mapped[str] = mapped_column(ForeignKey("instruments.isin"))
    day: Mapped[dt.date] = mapped_column(Date)
    kind: Mapped[DividendKind] = mapped_column(_str_enum(DividendKind))
    currency: Mapped[str] = mapped_column(String(3))
    amount: Mapped[Decimal] = mapped_column(Amount)
    fx_to_eur: Mapped[Decimal] = mapped_column(Rate)


class Position(Base):
    """An open line of the latest IBKR report: the shares held on one listing."""

    __tablename__ = "positions"

    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"), primary_key=True)
    report_date: Mapped[dt.date] = mapped_column(Date)
    quantity: Mapped[Decimal] = mapped_column(Amount)
    mark_price: Mapped[Decimal] = mapped_column(Amount)
    """IBKR's closing price of the report date, in the listing's currency."""
    fx_to_eur: Mapped[Decimal] = mapped_column(Rate)


class Price(Base):
    """A daily close of an EODHD symbol, in the symbol's own currency."""

    __tablename__ = "prices"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    close: Mapped[Decimal] = mapped_column(Amount)
    adjusted_close: Mapped[Decimal] = mapped_column(Amount)
    """The close with dividends reinvested and splits taken out."""


class Quote(Base):
    """The latest quote of an EODHD symbol (15 to 20 minutes behind)."""

    __tablename__ = "quotes"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    price: Mapped[Decimal] = mapped_column(Amount)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    """The time of the quote, as the source states it."""


class PriceMoment(Base):
    """A price during a day: every quote a price fetch brought, by the time the source
    states for it. A fetch that brings the same quote again (the exchange is closed)
    stores nothing new. Kept for a week; the range "1D" is drawn from these."""

    __tablename__ = "price_moments"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    price: Mapped[Decimal] = mapped_column(Amount)


class ExchangeRate(Base):
    """Euros for one unit of a currency on a day."""

    __tablename__ = "exchange_rates"

    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    eur_per_unit: Mapped[Decimal] = mapped_column(Rate)
    source: Mapped[str] = mapped_column(String(16))
    """`ibkr_flex` (IBKR's rate of the day; wins) or `eodhd`."""


class NetWorthDay(Base):
    """Net worth on one day. Stocks are IBKR's own daily stock value in euros."""

    __tablename__ = "net_worth_days"

    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    stocks: Mapped[Decimal] = mapped_column(Numeric(20, 2))


class BitcoinMove(Base):
    """One confirmed transaction of the wallet, added up: coins that arrived from outside
    or coins that were sent out. The wallet's own change is in neither. Rows are added
    and corrected by the wallet check and never removed."""

    __tablename__ = "bitcoin_moves"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    txid: Mapped[str] = mapped_column(String(64), unique=True)
    """The transaction's id: tells one move from another. Never shown or logged."""
    height: Mapped[int]
    """The block the transaction is in."""
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    """The time of that block."""
    sats: Mapped[int] = mapped_column(BigInteger)
    """Hundred-millionths of a bitcoin: positive for coins that arrived, negative for
    coins sent out (the network fee is part of what left)."""
    estimated_eur: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    """What the coins were worth at that day's Bitcoin price, in euros. Null until the
    day's price is stored."""
    typed_eur: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    """What the owner typed in as the cost of an arrival; it replaces the estimate."""
    in_wallet: Mapped[bool] = mapped_column(server_default=true())
    """False once the server no longer names the transaction for the key in Settings
    (the key of another wallet was typed in, or the key was removed). Such a row counts
    nowhere; it keeps its typed-in cost in case the transaction is named again."""


class Statistic(Base):
    """One value of an official statistics series, as its source published it."""

    __tablename__ = "statistics"

    series: Mapped[str] = mapped_column(String(32), primary_key=True)
    """Which series, e.g. `us_rate` (`plutos.collectors.stats`)."""
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    """The day the value is for; the first of the month for a monthly series."""
    value: Mapped[Decimal] = mapped_column(Amount)


# --- step 4: company figures ---


class CompanyFigure(Base):
    """One figure of a company for one quarter, as the company tagged it at SEC EDGAR."""

    __tablename__ = "company_figures"

    isin: Mapped[str] = mapped_column(ForeignKey("instruments.isin"), primary_key=True)
    figure: Mapped[str] = mapped_column(String(32), primary_key=True)
    """Which figure, e.g. `revenue` (`plutos.collectors.edgar.FIGURES`)."""
    period_end: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    """The last day of the quarter."""
    period_start: Mapped[dt.date | None] = mapped_column(Date)
    """The first day of the quarter; null for a figure at a point in time (cash, debt)."""
    value: Mapped[Decimal] = mapped_column(Numeric(28, 6))
    unit: Mapped[str] = mapped_column(String(16))
    """As EDGAR names it: `USD`, `USD/shares`, `shares`."""
    tag: Mapped[str] = mapped_column(String(128))
    """The tag the value came from, with its rule set: `us-gaap:Revenues`."""
    filed: Mapped[dt.date] = mapped_column(Date)
    """When the filing that carries the value was filed."""
    subtracted: Mapped[bool] = mapped_column(default=False)
    """True where the company reported a sum since the start of its year and the quarter
    is that sum less the sum up to the quarter before."""


class FilingKind(StrEnum):
    RESULTS = "results"  # a results announcement (form 8-K, item 2.02)
    REPORT = "report"  # a quarterly or annual report (10-Q, 10-K, 20-F, 40-F)
    INSIDER = "insider"  # a director's or officer's dealing (form 4)


class Filing(Base):
    """A filing of a company at SEC EDGAR."""

    __tablename__ = "filings"
    __table_args__ = (Index("ix_filings_isin_kind_filed", "isin", "kind", "filed"),)

    accession: Mapped[str] = mapped_column(String(20), primary_key=True)
    """EDGAR's number of the filing, `0001045810-26-000123`."""
    isin: Mapped[str] = mapped_column(ForeignKey("instruments.isin"))
    kind: Mapped[FilingKind] = mapped_column(_str_enum(FilingKind))
    form: Mapped[str] = mapped_column(String(16))
    filed: Mapped[dt.date] = mapped_column(Date)
    accepted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    """When EDGAR received it: the time a results announcement came out."""
    period: Mapped[dt.date | None] = mapped_column(Date)
    """The day the filing reports on: the end of the quarter for a report."""
    document: Mapped[str | None] = mapped_column(String(128))
    """The file name of the filing's main document."""
    exhibit: Mapped[str | None] = mapped_column(String(128))
    """For a results announcement: the file name of the announcement itself (exhibit 99)."""


# --- step 5: the Claude jobs ---


class DateKind(StrEnum):
    REPORT = "report"  # a company's next results; `subject` is its ISIN
    ECONOMY = "economy"  # a rate decision or a release; `subject` is the event's id


class ComingDate(Base):
    """The latest lookup of one coming date: a firm date with where it was found, or
    none ("not announced")."""

    __tablename__ = "dates"

    kind: Mapped[DateKind] = mapped_column(_str_enum(DateKind), primary_key=True)
    subject: Mapped[str] = mapped_column(String(32), primary_key=True)
    day: Mapped[dt.date | None] = mapped_column(Date)
    """Null: not announced, or the answer did not pass the checks."""
    time: Mapped[dt.time | None] = mapped_column(Time)
    """The time of day at the organisation's place, where its page states one."""
    source_url: Mapped[str | None] = mapped_column(Text)
    """The page on the organisation's own site the date stands on."""
    note: Mapped[str | None] = mapped_column(String(200))
    """Why there is no date, in a few words."""
    checked_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class NewsScope(StrEnum):
    POSITIONS = "positions"  # really about one or more positions (`news_links`)
    EVERYTHING = "everything"  # touches the whole market
    NONE = "none"  # about neither: not shown


class NewsItem(Base):
    """A news item as EODHD delivered it, and what the news job decided about it."""

    __tablename__ = "news"
    __table_args__ = (
        UniqueConstraint("link"),
        Index("ix_news_published_at", "published_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    link: Mapped[str] = mapped_column(Text)
    published_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    symbols: Mapped[list[str]] = mapped_column(JsonValue, default=list)
    """The tickers the vendor tagged. Kept as delivered; the pages never use them."""
    fetched_for: Mapped[str] = mapped_column(String(32))
    judged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    """Null until the news job has decided about the item."""
    scope: Mapped[NewsScope | None] = mapped_column(_str_enum(NewsScope))
    topic: Mapped[str | None] = mapped_column(String(32))
    """For an item that touches everything: what it is about (`Rates`, `Energy`, ...)."""
    what: Mapped[str | None] = mapped_column(Text)
    """What happened, in one sentence."""
    why: Mapped[str | None] = mapped_column(Text)
    """Why it matters, in one sentence."""


class NewsLink(Base):
    """A position a news item is really about, as the news job decided."""

    __tablename__ = "news_links"

    news_id: Mapped[int] = mapped_column(
        ForeignKey("news.id", ondelete="CASCADE"), primary_key=True
    )
    isin: Mapped[str] = mapped_column(ForeignKey("instruments.isin"), primary_key=True)


class FilingText(Base):
    """A document of a filing as plain text: what a read was written from."""

    __tablename__ = "filing_texts"

    accession: Mapped[str] = mapped_column(ForeignKey("filings.accession"), primary_key=True)
    document: Mapped[str] = mapped_column(String(128), primary_key=True)
    """The file name inside the filing."""
    text: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Read(Base):
    """The read of one company's quarter in the fixed layout (`plutos.claude.reads`).

    `layout` holds a read only if it passed every check: the layout matched, every quote
    stands in one of the two documents and its headline numbers equal EDGAR's. A row
    without a layout records that the quarter was tried and why nothing was stored, so
    it is not tried, and paid for, without end.

    A read is first written from the results announcement alone (`report_accession` is
    null) and written again once the report is filed. If that second read fails a
    check, the first one stays.
    """

    __tablename__ = "reads"

    isin: Mapped[str] = mapped_column(ForeignKey("instruments.isin"), primary_key=True)
    period_end: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    """The last day of the quarter the read is about."""
    results_accession: Mapped[str] = mapped_column(ForeignKey("filings.accession"))
    report_accession: Mapped[str | None] = mapped_column(ForeignKey("filings.accession"))
    """The filings it was written from; their text is in `filing_texts`. Without a report
    it was written from the announcement alone."""
    layout: Mapped[dict[str, Any] | None] = mapped_column(JsonValue)
    model: Mapped[str] = mapped_column(String(64))
    written_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    """When the read was written, or last tried."""
    attempts: Mapped[int] = mapped_column(default=1)
    """Tries from the documents named above."""
    refresh_attempts: Mapped[int] = mapped_column(default=0)
    """Tries to write the read again with the report that stored nothing."""
    error: Mapped[str | None] = mapped_column(Text)
    """Why the last try stored no read."""


class ClaudeBatch(Base):
    """Requests handed to the Batch API whose answers have not been collected yet."""

    __tablename__ = "claude_batches"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    """The API's id of the batch."""
    job: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(64))
    submitted_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    """Null while the answers are still outstanding."""
    requests: Mapped[dict[str, Any]] = mapped_column(JsonValue)
    """What each request was for, by its `custom_id`."""
