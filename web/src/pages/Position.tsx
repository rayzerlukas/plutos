import { useState } from "react";
import { Link, useParams } from "react-router";
import {
  ApiError,
  type Brief,
  type Position as PositionData,
  type Range,
  type Read,
} from "../api/client";
import { useBrief, useMeta, usePosition } from "../api/hooks";
import { indexOfDay, type Measure, PRICE_STEPS } from "../components/chart";
import { figure } from "../components/FigureLine";
import { KeyFigures } from "../components/KeyFigures";
import { LineChart } from "../components/LineChart";
import { NewsList } from "../components/NewsList";
import { barHeights, changedLines } from "../components/reads";
import {
  amount,
  calendarDay,
  cents,
  count,
  eur,
  isoDay,
  pct,
  price,
  priceShort,
  share,
  signedEur,
  signedPrice,
} from "../format";
import { RANGES, WORDS, whenOf } from "../ranges";

const tone = (value: number) => (value >= 0 ? "up" : "down");
const LATEST_BUYS = 5;

export function Position() {
  const { isin = "" } = useParams();
  const [range, setRange] = useState<Range>("6M");
  const meta = useMeta();
  const held = usePosition(isin, range);
  const brief = useBrief(isin);
  const timeZone = meta.data?.timezone ?? "Europe/Berlin";
  const data = held.data;

  if (!data) {
    return (
      <>
        <div className="page-head" aria-busy={held.isPending}>
          <div>
            <Link className="back" to="/positions">
              Back to all positions
            </Link>
          </div>
        </div>
        {held.isError ? (
          <section className="card">
            <h1 className="big-number none">Not available</h1>
            {held.error instanceof ApiError && held.error.status === 404 ? null : (
              <p className="error">{held.error.message}</p>
            )}
          </section>
        ) : null}
      </>
    );
  }

  return (
    <>
      <div className="page-head">
        <div>
          <Link className="back" to="/positions">
            Back to all positions
          </Link>
          <h1>{data.name}</h1>
          <div className="page-sub">
            {data.lines
              .map((line) =>
                [line.symbol, line.where, line.value === null ? "no price" : ""]
                  .filter(Boolean)
                  .join(" · "),
              )
              .join(", ")}
          </div>
        </div>
        {data.kind === "company" ? (
          <div className="pills">
            <span className="pill label-pill">
              Sector: {data.sector ?? <span className="muted">Not available</span>}
            </span>
            <span className="pill label-pill">
              Country: {data.country ?? <span className="muted">Not available</span>}
            </span>
            <span className="pill label-pill">
              Company size: {data.size ?? <span className="muted">Not available</span>}
            </span>
          </div>
        ) : null}
      </div>
      <Tiles data={data} brief={brief.data} />
      <PriceChart data={data} range={range} onRangeChange={setRange} timeZone={timeZone} />
      <KeyFigures isin={data.isin} />
      {brief.data?.read ? (
        <div className="columns">
          <div className="wide">
            <LatestRead read={brief.data.read} />
            <Buys data={data} />
          </div>
          <div className="narrow">
            <Outlook read={brief.data.read} />
            <Connected read={brief.data.read} />
          </div>
        </div>
      ) : (
        <Buys data={data} />
      )}
      {brief.data ? (
        <section className="card news-card">
          <h2>News and drivers for {data.name}</h2>
          <NewsList news={brief.data.news} timeZone={timeZone} />
        </section>
      ) : null}
    </>
  );
}

function Tile({
  label,
  value,
  sub,
  className,
}: {
  label: string;
  value: string | null;
  sub?: string;
  className?: string;
}) {
  return (
    <div className="tile">
      <div className="label">{label}</div>
      <div className={`value ${value === null ? "none" : (className ?? "")}`}>
        {value ?? "Not available"}
      </div>
      <div className="sub">{sub}</div>
    </div>
  );
}

function Tiles({ data, brief }: { data: PositionData; brief: Brief | undefined }) {
  const buys = data.buys_count;
  const next = brief?.next_report;
  return (
    <div className="tiles">
      {data.value === null ? (
        <Tile label="Your value" value="no price" className="none" />
      ) : (
        <Tile label="Your value" value={eur(data.value)} />
      )}
      <Tile
        label="Share of total"
        value={data.share_pct === null ? null : share(data.share_pct)}
        sub={`of ${eur(data.net_worth)}`}
      />
      <Tile
        label="Shares"
        value={count(data.shares)}
        sub={data.price === null ? undefined : `at ${price(data.price)}`}
      />
      <Tile
        label="Average buy price"
        value={data.average_buy_price === null ? null : price(data.average_buy_price)}
        sub={buys ? `${buys} ${buys === 1 ? "buy" : "buys"}` : undefined}
      />
      <Tile
        label="Gain since buying"
        value={data.gain === null ? null : signedEur(data.gain)}
        sub={data.gain_pct === null ? undefined : pct(data.gain_pct)}
        className={data.gain === null ? undefined : tone(data.gain)}
      />
      {data.kind === "company" && next ? (
        next.available && !next.day ? (
          <Tile label="Next earnings" value="Not announced" className="none" />
        ) : (
          <Tile label="Next earnings" value={next.day ? calendarDay(next.day) : null} />
        )
      ) : null}
    </div>
  );
}

function PriceChart({
  data,
  range,
  onRangeChange,
  timeZone,
}: {
  data: PositionData;
  range: Range;
  onRangeChange: (range: Range) => void;
  timeZone: string;
}) {
  const first = data.points[0];
  const last = data.points[data.points.length - 1];
  const when = whenOf(data.range, data.intraday, last?.t ?? "", timeZone);
  const days = data.points.map((point) => isoDay(new Date(point.t), timeZone));
  // a dot where each buy sits on the line; buys before the line starts have none
  const dots = [
    ...new Set(
      data.buys
        .map((buy) => indexOfDay(days, buy.day))
        .filter((index): index is number => index !== null),
    ),
  ];
  const headline = (
    <>
      <h2>Share price</h2>
      <div className="chart-notes">
        {data.change_pct === null ? null : (
          <span>
            <b className={tone(data.change_pct)}>{pct(data.change_pct)}</b> {WORDS[data.range]}
          </span>
        )}
        {data.buys.length ? (
          <span>
            <i className="buy" />
            Your buys
          </span>
        ) : null}
        {data.average_buy_price === null ? null : (
          <span>
            <i className="average" />
            Your average buy price
          </span>
        )}
      </div>
    </>
  );
  return (
    <section className="card">
      <LineChart
        look="blue"
        points={data.points}
        dots={dots}
        level={data.average_buy_price ?? undefined}
        steps={PRICE_STEPS}
        ranges={RANGES}
        range={range}
        onRangeChange={onRangeChange}
        rangeLabel="Time range"
        label="Share price"
        headline={headline}
        seriesKey={`${data.isin} ${data.range}`}
        formatValue={price}
        formatChange={signedPrice}
        formatPct={pct}
        formatTick={priceShort}
        formatResult={(m: Measure) => `${signedPrice(m.change)} (${pct(m.performancePct)})`}
        formatWhen={when}
        startLabel={first ? when(first) : ""}
        endLabel={data.intraday ? "Now" : "Today"}
      />
    </section>
  );
}

// --- what the reads job stored ---

function RevenueBars({ read }: { read: Read }) {
  const bars = read.revenue_bars ?? [];
  const first = bars[0];
  const last = bars[bars.length - 1];
  if (!first || !last) return null;
  const currency = read.currency ?? null;
  const heights = barHeights(bars.map((bar) => bar.revenue));
  const back = bars.length - 1;
  return (
    <>
      <h3 className="caps">
        {bars.length === 1 ? "Revenue, latest quarter" : `Revenue, last ${bars.length} quarters`}
      </h3>
      <div className="revenue-bars" role="img" aria-label="Revenue per quarter">
        {bars.map((bar, index) => (
          <div key={bar.period_end} title={calendarDay(bar.period_end)}>
            <span
              className={index === back ? "revenue-bar latest" : "revenue-bar"}
              style={{ height: heights[index] }}
            />
          </div>
        ))}
      </div>
      <div className="bar-notes">
        <span>
          {back === 0
            ? ""
            : `${amount(first.revenue, currency)}, ${back === 1 ? "1 quarter" : `${back} quarters`} ago`}
        </span>
        <span>{amount(last.revenue, currency)}, latest</span>
      </div>
    </>
  );
}

function LatestRead({ read }: { read: Read }) {
  return (
    <section className="card">
      <div className="card-head baseline">
        <h2>Latest earnings read</h2>
        <span className="small muted">
          {read.available && read.period_end ? (
            <>
              Quarter to {calendarDay(read.period_end)}
              {read.results_out ? ` · reported ${calendarDay(read.results_out)}` : ""} ·{" "}
            </>
          ) : null}
          <Link to={`/reports/${read.isin}`}>The full read</Link>
        </span>
      </div>
      {read.available && read.verdict ? (
        <>
          <p className="read-verdict" title={read.verdict.quote}>
            {read.verdict.text}
          </p>
          {read.changed ? (
            <>
              <h3 className="caps">What changed since last quarter</h3>
              <ul className="changed-list">
                {changedLines(read.changed, read.currency ?? null).map((line) => (
                  <li key={line.label}>
                    {line.label}: {line.text ?? <span className="muted">{line.missing}</span>}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          <RevenueBars read={read} />
          <h3 className="caps">The reading</h3>
          <p className="reading">
            {read.reading.map((sentence) => (
              <span key={sentence.text} title={sentence.quote}>
                {sentence.text}{" "}
              </span>
            ))}
          </p>
        </>
      ) : (
        <div className="empty-row">Not available</div>
      )}
    </section>
  );
}

function Outlook({ read }: { read: Read }) {
  return (
    <section className="card">
      <h2>Outlook</h2>
      {read.available ? (
        <div className="said-list">
          {read.guidance.map((range) => (
            <div key={range.label} title={range.quote ?? undefined}>
              <span className="muted">{range.label}</span>
              {range.low === null || range.high === null ? (
                <span className="muted">Not reported</span>
              ) : (
                <span className="strong">
                  {figure(range.unit, range.low, read.currency ?? null)} to{" "}
                  {figure(range.unit, range.high, read.currency ?? null)}
                </span>
              )}
            </div>
          ))}
          {read.outlook.map((item) => (
            <div key={item.label} className="stacked" title={item.quote ?? undefined}>
              <span className="muted">{item.label}</span>
              {item.text === null ? (
                <span className="muted">Not reported</span>
              ) : (
                <span>{item.text}</span>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="empty-row">Not available</div>
      )}
    </section>
  );
}

function Connected({ read }: { read: Read }) {
  return (
    <section className="card">
      <h2>Connected positions</h2>
      {!read.available ? (
        <div className="empty-row">Not available</div>
      ) : read.connections.length === 0 ? (
        <div className="empty-row">No ties to your other holdings in this report</div>
      ) : (
        <ul className="ties">
          {read.connections.map((tie) => (
            <li key={tie.isin} title={tie.quote}>
              <Link className="strong" to={`/positions/${tie.isin}`}>
                {tie.name}
              </Link>{" "}
              <span className="muted">{tie.tie}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Buys({ data }: { data: PositionData }) {
  const total = data.buys.length;
  const shown = data.buys.slice(0, LATEST_BUYS);
  return (
    <section className="card table-card">
      <div className="card-head baseline">
        <h2>Your buys</h2>
        {total ? (
          <span className="small muted">
            {total > LATEST_BUYS ? `Latest ${LATEST_BUYS} of ${total}` : `${total} in total`} · from
            your IBKR Flex query
          </span>
        ) : null}
      </div>
      {total === 0 ? (
        <div className="empty-row">Not available</div>
      ) : (
        <div className="scroll-x">
          <div className="table buys">
            <div className="head">
              <span>Date</span>
              <span>Bought</span>
              <span className="right">Price paid</span>
              <span className="right">Cost</span>
              <span className="right">Worth now</span>
              <span className="right">Gain</span>
            </div>
            {shown.map((buy) => (
              <div key={`${buy.day} ${buy.shares} ${buy.cost}`} className="row">
                <span className="muted">{calendarDay(buy.day)}</span>
                <span>
                  {count(buy.shares)} {buy.shares === 1 ? "share" : "shares"}
                </span>
                <span className="right">{price(buy.price)}</span>
                <span className="right">{cents(buy.cost)}</span>
                <span className={buy.worth === null ? "right muted" : "right"}>
                  {buy.worth === null ? "no price" : eur(buy.worth)}
                </span>
                {buy.gain_pct === null ? (
                  <span className="right muted">Not available</span>
                ) : (
                  <span className={`right strong ${tone(buy.gain_pct)}`}>{pct(buy.gain_pct)}</span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
