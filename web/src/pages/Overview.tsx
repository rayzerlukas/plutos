import { useState } from "react";
import type { NetWorth, Range } from "../api/client";
import { useMeta, useNetWorth } from "../api/hooks";
import { type ChartPoint, LineChart } from "../components/LineChart";
import { clock, dayMonth, eur, eurShort, monthYear, pct, signedEur, weekdayClock } from "../format";

const RANGES: readonly Range[] = ["1D", "1W", "1M", "3M", "6M", "1Y", "5Y", "All"];

const WORDS: Record<Range, string> = {
  "1D": "today",
  "1W": "this week",
  "1M": "in the last month",
  "3M": "in the last 3 months",
  "6M": "in the last 6 months",
  "1Y": "in the last year",
  "5Y": "in the last 5 years",
  All: "since the start",
};

const DAY_MS = 86_400_000;
const tone = (value: number) => (value >= 0 ? "up" : "down");

/** How a point's time is written: by the clock within a day, by date beyond it. */
function whenOf(data: NetWorth, timeZone: string) {
  const end = new Date(data.points[data.points.length - 1]?.t ?? 0).getTime();
  return (point: ChartPoint) => {
    const at = new Date(point.t);
    if (data.range === "1D") return clock(at, timeZone);
    if (data.range === "1W") return weekdayClock(at, timeZone);
    const daysBack = (end - at.getTime()) / DAY_MS;
    return daysBack > 300 ? monthYear(at, timeZone) : dayMonth(at, timeZone);
  };
}

export function Overview() {
  const [range, setRange] = useState<Range>("6M");
  const meta = useMeta();
  const worth = useNetWorth(range);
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
  if (!data.available || !summary || !first) {
    return (
      <section className="card">
        <div>
          <h1 className="eyebrow">Net worth</h1>
          <div className="big-number none">Not available</div>
        </div>
      </section>
    );
  }

  const when = whenOf(data, timeZone);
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

  return (
    <section className="card">
      <LineChart
        points={data.points}
        ranges={RANGES}
        range={range}
        onRangeChange={setRange}
        rangeLabel="Time range for the whole page"
        label="Net worth"
        headline={headline}
        seriesKey={data.range}
        formatValue={eur}
        formatChange={signedEur}
        formatPct={pct}
        formatTick={eurShort}
        formatWhen={when}
        startLabel={when(first)}
        endLabel={data.intraday ? "Now" : "Today"}
        measureNote={
          data.intraday ? undefined : "the euros include money you added, the % does not"
        }
      />
    </section>
  );
}
