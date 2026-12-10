import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, type Range, type Watched as WatchedData } from "../api/client";
import { useMeta, useUnwatch, useWatched, useWatchedBrief } from "../api/hooks";
import { type Measure, PRICE_STEPS } from "../components/chart";
import { KeyFigures } from "../components/KeyFigures";
import { LineChart } from "../components/LineChart";
import { NewsList } from "../components/NewsList";
import { Connected, LatestRead, Outlook } from "../components/ReadCards";
import { calendarDay, pct, price, priceShort, signedPrice } from "../format";
import { RANGES, WORDS, whenOf } from "../ranges";

const KINDS = { company: "Company", fund: "Fund", bitcoin: "Bitcoin" } as const;
const tone = (value: number) => (value >= 0 ? "up" : "down");

/** The page of something watched: a position's page without what needs a purchase
 * (value, gain, dividends, buys). A watched company has its key figures, its next
 * report date and its reads like one that is held. */
export function Watched() {
  const { isin = "" } = useParams();
  const [range, setRange] = useState<Range>("6M");
  const meta = useMeta();
  const watched = useWatched(isin, range);
  const brief = useWatchedBrief(isin);
  const remove = useUnwatch();
  const navigate = useNavigate();
  const timeZone = meta.data?.timezone ?? "Europe/Berlin";
  const readOnly = meta.data?.demo !== false;
  const data = watched.data;
  const next = brief.data?.next_report;
  const read = brief.data?.read;

  if (!data) {
    return (
      <>
        <div className="page-head" aria-busy={watched.isPending}>
          <div>
            <Link className="back" to="/positions">
              Back to all positions
            </Link>
          </div>
        </div>
        {watched.isError ? (
          <section className="card">
            <h1 className="big-number none">Not available</h1>
            {watched.error instanceof ApiError && watched.error.status === 404 ? null : (
              <p className="error">{watched.error.message}</p>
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
            {data.ticker} · {data.exchange}
          </div>
        </div>
        <div className="pills">
          <span className="pill label-pill">Watchlist · {KINDS[data.kind]}</span>
          <button
            type="button"
            className="btn plain"
            disabled={readOnly || remove.isPending}
            onClick={() => remove.mutate(data.isin, { onSuccess: () => navigate("/positions") })}
          >
            Remove from the watchlist
          </button>
        </div>
      </div>
      {remove.isError ? <div className="error">{remove.error.message}</div> : null}
      <div className="tiles">
        <div className="tile">
          <div className="label">Price</div>
          <div className={`value ${data.price === null ? "none" : ""}`}>
            {data.price === null ? "Not available" : price(data.price)}
          </div>
          <div className="sub">{data.priced_from}</div>
        </div>
        <div className="tile">
          <div className="label">Change</div>
          <div className={`value ${data.change_pct === null ? "none" : tone(data.change_pct)}`}>
            {data.change_pct === null ? "Not available" : pct(data.change_pct)}
          </div>
          <div className="sub">{data.change_pct === null ? "" : WORDS[data.range]}</div>
        </div>
        <div className="tile">
          <div className="label">On the watchlist since</div>
          <div className="value">{calendarDay(data.added)}</div>
          <div className="sub" />
        </div>
        {data.kind === "company" && next ? (
          <div className="tile">
            <div className="label">Next earnings</div>
            <div className={`value ${next.day ? "" : "none"}`}>
              {next.day
                ? calendarDay(next.day)
                : next.available
                  ? "Not announced"
                  : "Not available"}
            </div>
            <div className="sub" />
          </div>
        ) : null}
      </div>
      <PriceChart data={data} range={range} onRangeChange={setRange} timeZone={timeZone} />
      <KeyFigures isin={data.isin} watched />
      {read ? (
        <div className="columns">
          <div className="wide">
            <LatestRead read={read} />
          </div>
          <div className="narrow">
            <Outlook read={read} />
            <Connected read={read} />
          </div>
        </div>
      ) : null}
      {brief.data ? (
        <section className="card news-card">
          <h2>News and drivers for {data.name}</h2>
          <NewsList news={brief.data.news} timeZone={timeZone} />
        </section>
      ) : null}
    </>
  );
}

function PriceChart({
  data,
  range,
  onRangeChange,
  timeZone,
}: {
  data: WatchedData;
  range: Range;
  onRangeChange: (range: Range) => void;
  timeZone: string;
}) {
  const first = data.points[0];
  const last = data.points[data.points.length - 1];
  const when = whenOf(data.range, data.intraday, last?.t ?? "", timeZone);
  const headline = (
    <>
      <h2>Share price</h2>
      <div className="chart-notes">
        {data.change_pct === null ? null : (
          <span>
            <b className={tone(data.change_pct)}>{pct(data.change_pct)}</b> {WORDS[data.range]}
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
