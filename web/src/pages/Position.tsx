import { useState } from "react";
import { Link, useParams } from "react-router";
import {
  ApiError,
  type Brief,
  type Buy,
  type Position as PositionData,
  type Range,
  type StackRow,
} from "../api/client";
import { useArrivalCost, useBrief, useMeta, usePosition } from "../api/hooks";
import { indexOfDay, type Measure, PRICE_STEPS } from "../components/chart";
import { KeyFigures } from "../components/KeyFigures";
import { LineChart } from "../components/LineChart";
import { NewsList } from "../components/NewsList";
import { Connected, LatestRead, Outlook } from "../components/ReadCards";
import { Sparkline } from "../components/Sparkline";
import {
  calendarDay,
  cents,
  coins,
  count,
  eur,
  isoDay,
  pct,
  price,
  priceShort,
  share,
  signedCoins,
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
      {data.kind === "bitcoin" ? <Stack rows={data.stack} /> : <KeyFigures isin={data.isin} />}
      {data.kind === "bitcoin" ? (
        <CoinBuys data={data} />
      ) : brief.data?.read ? (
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
        label={data.kind === "bitcoin" ? "Amount held" : "Shares"}
        value={data.kind === "bitcoin" ? coins(data.shares, 4) : count(data.shares)}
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
  const title = data.kind === "bitcoin" ? "Bitcoin price" : "Share price";
  const headline = (
    <>
      <h2>{title}</h2>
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
        label={title}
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

const STACK_CHANGE = "Last 3 months";

/** What is in the wallet and what went into it: now, against three months ago, and
 * month by month. */
function Stack({ rows }: { rows: StackRow[] }) {
  const months = Math.max(0, ...rows.map((row) => row.trend.length));
  const text = (row: StackRow, value: number, signed: boolean) =>
    row.unit === "btc"
      ? (signed ? signedCoins : coins)(value)
      : (signed ? signedPrice : price)(value);
  return (
    <section className="card">
      <h2>Your stack</h2>
      <div className="stack-rows">
        <div className="figure-row figure-head">
          <span />
          <span>Latest</span>
          <span>{STACK_CHANGE}</span>
          <span>{months === 1 ? "1 month" : `${months} months`}</span>
        </div>
        {rows.map((row) => (
          <div key={row.label} className="figure-row">
            <span>{row.label}</span>
            {row.value === null ? (
              <span className="figure-none">Not available</span>
            ) : (
              <span className="figure-value">{text(row, row.value, false)}</span>
            )}
            {row.value === null ? (
              <span />
            ) : row.change === null ? (
              <span className="figure-none">Not available</span>
            ) : (
              <span className="figure-change flat">{text(row, row.change, true)}</span>
            )}
            <Sparkline values={row.trend} />
          </div>
        ))}
      </div>
    </section>
  );
}

/** The coins that arrived in the wallet. What one of them cost is the day's price until
 * the owner types in what was paid; an empty field goes back to the day's price. */
function CoinBuys({ data }: { data: PositionData }) {
  const [all, setAll] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const save = useArrivalCost();
  const total = data.buys.length;
  const shown = all ? data.buys : data.buys.slice(0, LATEST_BUYS);

  const open = (buy: Buy) => {
    save.reset();
    setEditing(buy.arrival);
    setDraft(buy.arrival_cost === null ? "" : String(buy.arrival_cost));
  };
  const typed = draft.trim() === "" ? null : Number(draft);
  const valid = typed === null || (Number.isFinite(typed) && typed > 0);
  const send = (buy: Buy) => {
    if (buy.arrival === null || !valid) return;
    // nothing typed, or the figure that was there: an estimate stays an estimate
    const same = typed === null ? !buy.typed_in : typed === buy.arrival_cost;
    if (same) {
      setEditing(null);
      return;
    }
    save.mutate({ arrival: buy.arrival, cost: typed }, { onSuccess: () => setEditing(null) });
  };

  return (
    <section className="card table-card">
      <div className="card-head baseline">
        <h2>Your buys</h2>
        {total ? (
          <span className="small muted">
            {!all && total > LATEST_BUYS
              ? `Latest ${LATEST_BUYS} of ${total}`
              : `${total} in total`}{" "}
            · read from your wallet · cost estimated from the day’s price until you adjust it
          </span>
        ) : null}
      </div>
      {total === 0 ? (
        <div className="empty-row">Not available</div>
      ) : (
        <div className="scroll-x">
          <div className="table buys coin">
            <div className="head">
              <span>Date</span>
              <span>Bought</span>
              <span className="right">Price paid</span>
              <span className="right">Cost</span>
              <span className="right">Worth now</span>
              <span className="right">Gain</span>
              <span />
            </div>
            {shown.map((buy) => {
              const day = calendarDay(buy.day);
              const edited = buy.arrival !== null && editing === buy.arrival;
              return (
                <div key={buy.arrival ?? `${buy.day} ${buy.shares}`} className="row">
                  <span className="muted">{day}</span>
                  <span>{coins(buy.shares)}</span>
                  <span className="right">{price(buy.price)}</span>
                  <span className="right">
                    {edited ? (
                      <input
                        type="number"
                        min={0}
                        step={0.01}
                        value={draft}
                        aria-label={`Cost in euros of the buy on ${day}`}
                        aria-invalid={!valid}
                        onChange={(event) => setDraft(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") send(buy);
                          if (event.key === "Escape") setEditing(null);
                        }}
                      />
                    ) : (
                      <>
                        <span className="cost">{cents(buy.cost)}</span>
                        <span className="cost-mark">{buy.typed_in ? "typed in" : "estimated"}</span>
                      </>
                    )}
                  </span>
                  <span className={buy.worth === null ? "right muted" : "right"}>
                    {buy.worth === null ? "no price" : eur(buy.worth)}
                  </span>
                  {buy.gain_pct === null ? (
                    <span className="right muted">Not available</span>
                  ) : (
                    <span className={`right strong ${tone(buy.gain_pct)}`}>
                      {pct(buy.gain_pct)}
                    </span>
                  )}
                  <span className="right">
                    {buy.arrival === null ? null : edited ? (
                      <button
                        type="button"
                        className="btn primary tiny"
                        aria-label={`Save the cost of the buy on ${day}`}
                        disabled={!valid || save.isPending}
                        onClick={() => send(buy)}
                      >
                        Save
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn tiny"
                        aria-label={`Adjust the cost of the buy on ${day}`}
                        onClick={() => open(buy)}
                      >
                        Adjust
                      </button>
                    )}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}
      {save.isError ? <div className="error">{save.error.message}</div> : null}
      {total > LATEST_BUYS ? (
        <div className="table-foot">
          <button type="button" className="btn tiny" onClick={() => setAll(!all)}>
            {all ? `Show the latest ${LATEST_BUYS}` : `Show all ${total}`}
          </button>
        </div>
      ) : null}
    </section>
  );
}
