import { useState } from "react";
import { Link, useParams } from "react-router";
import {
  ApiError,
  type FigureBlock,
  type FigureRow,
  type Position as PositionData,
  type Range,
} from "../api/client";
import { useFigures, useMeta, usePosition } from "../api/hooks";
import { indexOfDay, type Measure, PRICE_STEPS } from "../components/chart";
import { LineChart } from "../components/LineChart";
import { Sparkline } from "../components/Sparkline";
import {
  amount,
  calendarDay,
  cents,
  count,
  eur,
  isoDay,
  pct,
  percent,
  perShare,
  points,
  price,
  priceShort,
  share,
  sharesOut,
  signedEur,
  signedPrice,
  times,
} from "../format";
import { RANGES, WORDS, whenOf } from "../ranges";

const tone = (value: number) => (value >= 0 ? "up" : "down");
const LATEST_BUYS = 5;

export function Position() {
  const { isin = "" } = useParams();
  const [range, setRange] = useState<Range>("6M");
  const meta = useMeta();
  const held = usePosition(isin, range);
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
              Company size: {data.size ?? <span className="muted">Not available</span>}
            </span>
          </div>
        ) : null}
      </div>
      <Tiles data={data} />
      <PriceChart data={data} range={range} onRangeChange={setRange} timeZone={timeZone} />
      <KeyFigures isin={data.isin} />
      <Buys data={data} />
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

function Tiles({ data }: { data: PositionData }) {
  const buys = data.buys_count;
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

// --- key figures ---

function figure(unit: FigureRow["unit"], value: number, currency: string | null): string {
  switch (unit) {
    case "money":
      return amount(value, currency);
    case "per_share":
      return perShare(value, currency);
    case "percent":
      return percent(value);
    case "percent2":
      return percent(value, 2);
    case "times":
      return times(value);
    case "shares":
      return sharesOut(value);
    case "euros":
      return perShare(value, "EUR");
  }
}

function changeText(row: FigureRow, currency: string | null): string | null {
  const change = row.change;
  if (!change) return null;
  if (change.kind === "none") return "none";
  if (change.kind === "note") return change.note ?? null;
  if (change.value === null || change.value === undefined) return null;
  if (change.kind === "percent") return pct(change.value);
  if (change.kind === "points") return points(change.value);
  if (change.kind === "was") return `was ${figure(row.unit, change.value, currency)}`;
  return figure(row.unit, change.value, currency);
}

function Block({
  block,
  currency,
  quarters,
}: {
  block: FigureBlock;
  currency: string | null;
  quarters: number;
}) {
  return (
    <section className="figure-block" aria-label={block.title}>
      <div className="figure-row figure-head">
        <h3>{block.title}</h3>
        <span>Latest</span>
        <span>{block.column}</span>
        <span>{quarters === 1 ? "1 quarter" : `${quarters} quarters`}</span>
      </div>
      {block.rows.map((row) => {
        const change = changeText(row, currency);
        return (
          <div key={row.id} className="figure-row">
            <span>{row.label}</span>
            {row.value === null ? (
              <span className="figure-none">Not available</span>
            ) : (
              <span className="figure-value">{figure(row.unit, row.value, currency)}</span>
            )}
            {row.value === null ? (
              <span />
            ) : change === null ? (
              <span className="figure-none">Not available</span>
            ) : (
              <span className={`figure-change ${row.change?.tone ?? "flat"}`}>{change}</span>
            )}
            <Sparkline values={row.trend} />
          </div>
        );
      })}
    </section>
  );
}

function KeyFigures({ isin }: { isin: string }) {
  const figures = useFigures(isin);
  const data = figures.data;
  return (
    <section className="card" aria-busy={figures.isPending}>
      <div className="card-head baseline">
        <h2>Key figures</h2>
        {data?.available && data.quarter_end ? (
          <span className="small muted">
            Quarter to {calendarDay(data.quarter_end)}
            {data.filed ? ` · reported ${calendarDay(data.filed)}` : ""}
          </span>
        ) : null}
      </div>
      {data?.available ? (
        <div className="figure-blocks">
          {data.blocks.map((block) => (
            <Block key={block.id} block={block} currency={data.currency} quarters={data.quarters} />
          ))}
        </div>
      ) : figures.isPending ? null : (
        <div className="empty-row">Not available</div>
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
