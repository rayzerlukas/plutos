import { useState } from "react";
import { Link } from "react-router";
import type { ComingEvent, ComingUp, NetWorth, Positions, Range, SplitPart } from "../api/client";
import { useComingUp, useMeta, useNetWorth, useNews, usePositions } from "../api/hooks";
import { PCT_STEPS } from "../components/chart";
import { type ChartPoint, LineChart } from "../components/LineChart";
import { NewsList } from "../components/NewsList";
import { Sparkline } from "../components/Sparkline";
import { calendarDay, eur, eurShort, pct, pctShort, share, signedEur } from "../format";
import { HEADS, RANGES, WORDS, whenOf } from "../ranges";

const tone = (value: number) => (value >= 0 ? "up" : "down");

/** What the yardstick of "Versus market" is called (the plan: the S&P 500 only). */
const MARKET = "S&P 500";

/** Both lines as performance since the start of the range, if the API gave both. */
function versusMarket(data: NetWorth): { you: ChartPoint[]; market: number[] } | null {
  const you: ChartPoint[] = [];
  const market: number[] = [];
  for (const point of data.points) {
    if (typeof point.performance_pct !== "number" || typeof point.market_pct !== "number") {
      return null;
    }
    you.push({ t: point.t, value: point.performance_pct });
    market.push(point.market_pct);
  }
  return you.length >= 2 ? { you, market } : null;
}

export function Overview() {
  const [range, setRange] = useState<Range>("6M");
  const [compare, setCompare] = useState(false);
  const meta = useMeta();
  const worth = useNetWorth(range);
  const held = usePositions(range);
  const coming = useComingUp();
  const news = useNews();
  const timeZone = meta.data?.timezone ?? "Europe/Berlin";
  const data = worth.data;

  if (worth.isError && !data) {
    return (
      <section className="card">
        <h1 className="eyebrow">Net worth</h1>
        <p className="error">{worth.error.message}</p>
      </section>
    );
  }
  if (!data) {
    return (
      <section className="card" aria-busy="true">
        <h1 className="eyebrow">Net worth</h1>
      </section>
    );
  }

  const summary = data.summary;
  const first = data.points[0];
  const last = data.points[data.points.length - 1];
  if (!data.available || !summary || !first || !last) {
    return (
      <section className="card">
        <div>
          <h1 className="eyebrow">Net worth</h1>
          <div className="big-number none">Not available</div>
        </div>
      </section>
    );
  }

  const when = whenOf(data.range, data.intraday, last.t, timeZone);
  const versus = versusMarket(data);
  const comparing = compare && versus !== null;
  const headline = (
    <>
      <h1 className="eyebrow">Net worth</h1>
      <div className="big-number">{eur(summary.net_worth)}</div>
      <div className="change-line">
        <span className={`figure ${tone(summary.change)}`}>{signedEur(summary.change)}</span>
        <span className={`figure ${tone(summary.performance_pct)}`}>
          {pct(summary.performance_pct)}
        </span>
        <span className="muted">performance {WORDS[data.range]}</span>
        {typeof summary.added === "number" ? (
          <span className="small muted">
            {eur(summary.added)} added by you, not counted in the % ·{" "}
            {signedEur(summary.change - summary.added)} from prices
          </span>
        ) : null}
      </div>
    </>
  );
  const toggle = (
    <button
      type="button"
      className="btn toggle"
      aria-pressed={comparing}
      disabled={!versus}
      onClick={() => setCompare((on) => !on)}
    >
      Versus market
    </button>
  );
  const legend =
    comparing && versus ? (
      <div className="line-legend">
        <span>
          <i className="you" />
          Your holdings <b>{pct(versus.you[versus.you.length - 1]?.value ?? 0)}</b>
        </span>
        <span>
          <i className="market" />
          {MARKET} <b>{pct(versus.market[versus.market.length - 1] ?? 0)}</b>
        </span>
      </div>
    ) : null;

  return (
    <>
      <section className="card">
        <LineChart
          points={comparing && versus ? versus.you : data.points}
          compare={
            comparing && versus
              ? { values: versus.market, first: "You", second: MARKET }
              : undefined
          }
          ranges={RANGES}
          range={range}
          onRangeChange={setRange}
          rangeLabel="Time range for the whole page"
          label={comparing ? `Performance of your holdings and of the ${MARKET}` : "Net worth"}
          headline={headline}
          extra={toggle}
          legend={legend}
          seriesKey={`${data.range} ${comparing}`}
          formatValue={comparing ? pct : eur}
          formatChange={signedEur}
          formatPct={pct}
          formatTick={comparing ? pctShort : eurShort}
          steps={comparing ? PCT_STEPS : undefined}
          formatWhen={when}
          startLabel={when(first)}
          endLabel={data.intraday ? "Now" : "Today"}
          measureNote={
            comparing
              ? "price performance only"
              : data.intraday
                ? undefined
                : "the euros include money you added, the % does not"
          }
        />
      </section>
      {held.data?.available ? <Held data={held.data} /> : null}
      {coming.data ? <Coming data={coming.data} /> : null}
      {news.data ? (
        <section className="card news-card">
          <h2>News and drivers</h2>
          <NewsList news={news.data} timeZone={timeZone} />
        </section>
      ) : null}
    </>
  );
}

// --- coming up ---

const shortDay = (day: string) => calendarDay(day).replace(/ \d{4}$/, "");

function ComingCard({ event }: { event: ComingEvent }) {
  const body = (
    <>
      <span className="coming-date">
        <i className={event.type === "Earnings" ? "earnings" : ""} />
        {shortDay(event.day)}
        {event.time ? `, ${event.time}` : ""}
      </span>
      <span className="coming-name">{event.name}</span>
      <span className="coming-type">{event.type}</span>
      <span className="coming-weight">
        {event.watched
          ? "Watchlist"
          : event.weight_pct === null
            ? event.isin
              ? ""
              : "all holdings"
            : `${share(event.weight_pct)} of net worth`}
      </span>
    </>
  );
  const className = event.heavy ? "coming-event heavy" : "coming-event";
  return event.isin ? (
    <Link className={className} to={`/${event.watched ? "watchlist" : "positions"}/${event.isin}`}>
      {body}
    </Link>
  ) : (
    <a className={className} href={event.source_url} target="_blank" rel="noreferrer">
      {body}
    </a>
  );
}

function Coming({ data }: { data: ComingUp }) {
  return (
    <section className="card">
      <h2>Coming up</h2>
      {data.available ? (
        <>
          <div className="scroll-x">
            <div
              className="coming"
              style={{
                gridTemplateColumns: data.weeks
                  .map((week) => (week.events.length ? "minmax(0, 1.6fr)" : "minmax(0, 0.5fr)"))
                  .join(" "),
              }}
            >
              {data.weeks.map((week, index) => (
                <div key={week.start} className="coming-week">
                  <div
                    className={`coming-label ${index === 0 ? "first" : ""} ${week.events.length ? "busy" : ""}`}
                  >
                    {week.events.length || index === 0
                      ? shortDay(week.start)
                      : String(Number(week.start.slice(8)))}
                  </div>
                  {week.events.map((event) => (
                    <ComingCard key={`${event.day} ${event.name}`} event={event} />
                  ))}
                </div>
              ))}
            </div>
          </div>
          {data.not_announced.length ? (
            <div className="small muted coming-open">
              Not announced:{" "}
              {data.not_announced.map((paper, index) => (
                <span key={paper.isin}>
                  {index ? ", " : ""}
                  <Link to={`/${paper.watched ? "watchlist" : "positions"}/${paper.isin}`}>
                    {paper.name}
                  </Link>
                </span>
              ))}
            </div>
          ) : null}
        </>
      ) : (
        <div className="empty-row">Not available</div>
      )}
    </section>
  );
}

/** The positions list and how the money splits, for the range chosen above. */
function Held({ data }: { data: Positions }) {
  const largest = Math.max(...data.positions.map((p) => p.value ?? 0), 0);
  return (
    <>
      <section className="card table-card">
        <div className="card-head">
          <h2>Positions</h2>
          <Link className="small muted" to="/positions">
            All plots
          </Link>
        </div>
        <div className="scroll-x">
          <div className="table holdings">
            <div className="head">
              <span>Position</span>
              <span className="right">Value</span>
              <span>Share of total</span>
              <span>{HEADS[data.range]}</span>
              <span className="right">Change</span>
            </div>
            {data.positions.map((p) => (
              <Link key={p.isin} className="row" to={`/positions/${p.isin}`}>
                <span>
                  <span className="strong">{p.name}</span> <span className="tag">{p.ticker}</span>
                </span>
                {p.value === null || p.share_pct === null ? (
                  <>
                    <span className="right muted">no price</span>
                    <span />
                  </>
                ) : (
                  <>
                    <span className="right">{eur(p.value)}</span>
                    <span className="share-bar">
                      <span className="track">
                        <i style={{ width: `${largest ? (p.value / largest) * 100 : 0}%` }} />
                      </span>
                      <span className="pct">{share(p.share_pct)}</span>
                    </span>
                  </>
                )}
                {p.change_pct === null ? (
                  <>
                    <span />
                    <span className="right muted">Not available</span>
                  </>
                ) : (
                  <>
                    <Sparkline values={p.spark} tone={tone(p.change_pct)} />
                    <span className={`right strong ${tone(p.change_pct)}`}>
                      {pct(p.change_pct)}
                    </span>
                  </>
                )}
              </Link>
            ))}
          </div>
        </div>
      </section>

      <section className="card">
        <h2>How it splits</h2>
        <div className="splits">
          <Split title="By kind" parts={data.by_kind} />
          <Split title="By currency" parts={data.by_currency} />
        </div>
      </section>
    </>
  );
}

const BLUES = ["#84b9f3", "#519ced", "#257de0", "#1757ac"];

function Split({ title, parts }: { title: string; parts: SplitPart[] }) {
  const colour = (index: number) => BLUES[Math.min(index, BLUES.length - 1)];
  const words = parts.map((p) => `${p.label} ${Math.round(p.share_pct)} percent`).join(", ");
  return (
    <div className="split">
      <div className="small muted">{title}</div>
      <div className="split-bar" role="img" aria-label={words}>
        {parts.map((part, i) => (
          <i key={part.label} style={{ flex: `${part.share_pct} 1 0`, background: colour(i) }} />
        ))}
      </div>
      <div className="split-legend">
        {parts.map((part, i) => (
          <span key={part.label}>
            <i style={{ background: colour(i) }} />
            {part.label} <b>{eur(part.value)}</b>{" "}
            <span className="muted">{Math.round(part.share_pct)}%</span>
          </span>
        ))}
      </div>
    </div>
  );
}
