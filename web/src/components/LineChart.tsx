// The one line chart of plutos: range buttons, a hover read-out and two-point measuring
// (click two points, see the change between them). Every page that draws a line uses this.
// It can also draw a second line to compare against, dots on the line (the owner's buys)
// and a level across the plot (the average buy price).
import {
  type KeyboardEvent,
  type MouseEvent,
  type PointerEvent,
  type ReactNode,
  useState,
} from "react";
import {
  areaPath,
  between,
  type ChartPoint,
  indexAt,
  linePath,
  type Measure,
  measure,
  positionOf,
  scaleOf,
  ticksOf,
  topOf,
} from "./chart";
import { RangeButtons } from "./RangeButtons";

export type { ChartPoint, Measure } from "./chart";

/** A second line on the same scale. Both lines are then percentages since the start. */
export type Compare = {
  /** One value per point of the first line. */
  values: readonly number[];
  /** How the two lines are called in the read-outs: "You", "Index". */
  first: string;
  second: string;
};

type Props<R extends string> = {
  /** The line, oldest point first. Fewer than two points draw "Not available". */
  points: readonly ChartPoint[];
  ranges: readonly R[];
  range: R;
  onRangeChange: (range: R) => void;
  /** What the range buttons choose, for screen readers. */
  rangeLabel: string;
  /** What the line shows, for screen readers: "Net worth". */
  label: string;
  /** Shown left of the range buttons, usually the headline figure. */
  headline?: ReactNode;
  /** Shown beside the range buttons. */
  extra?: ReactNode;
  /** Shown under the head: what the lines and dots stand for. */
  legend?: ReactNode;
  /** "blue" is the look of a single price, gold the look of the owner's own money. */
  look?: "gold" | "blue";
  compare?: Compare;
  /** Points that get a dot on the line, by index. */
  dots?: readonly number[];
  /** A value drawn as a level across the plot, if it lies inside it. */
  level?: number;
  /** The round values the grid may step by. */
  steps?: readonly number[];
  /** The measured result in words; by default the change and the performance. */
  formatResult?: (measured: Measure) => string;
  /** Changes when another line is shown; marks and hover start afresh then. */
  seriesKey?: string;
  formatValue: (value: number) => string;
  formatChange: (value: number) => string;
  formatPct: (value: number) => string;
  formatTick: (value: number) => string;
  formatWhen: (point: ChartPoint, index: number) => string;
  startLabel: string;
  endLabel: string;
  /** A short remark behind a measured result. */
  measureNote?: string;
};

export function LineChart<R extends string>(props: Props<R>) {
  const { points, ranges, range, onRangeChange, rangeLabel, headline, extra, legend } = props;
  return (
    <div className={`chart ${props.look ?? "gold"}`}>
      <div className="chart-head">
        <div>{headline}</div>
        <div className="chart-controls">
          <RangeButtons ranges={ranges} range={range} onChange={onRangeChange} label={rangeLabel} />
          {extra}
        </div>
      </div>
      {legend}
      {points.length >= 2 ? (
        <Plot key={props.seriesKey ?? range} {...props} />
      ) : (
        <div className="measure muted">Not available</div>
      )}
    </div>
  );
}

function Plot<R extends string>({
  points,
  label,
  formatValue,
  formatChange,
  formatPct,
  formatTick,
  formatWhen,
  startLabel,
  endLabel,
  measureNote,
  compare,
  dots,
  level,
  steps,
  formatResult,
}: Props<R>) {
  const [hover, setHover] = useState<number | null>(null);
  const [picked, setPicked] = useState<number[]>([]);

  const count = points.length;
  const last = count - 1;
  const values = points.map((p) => p.value);
  const others = compare?.values.slice(0, count);
  const scale = scaleOf(others ? [...values, ...others] : values);
  const marks = picked.filter((i) => i < count);
  const [markA, markB] = marks;
  const measured =
    markA !== undefined && markB !== undefined ? measure(points, markA, markB) : null;

  const when = (index: number) => {
    const point = points[index];
    return point ? formatWhen(point, index) : "";
  };
  const valueAt = (index: number) => formatValue(points[index]?.value ?? 0);
  /** A point in words: its time and value, or with a second line only its time. */
  const pointAt = (index: number) => (compare ? when(index) : `${when(index)} · ${valueAt(index)}`);
  const bothAt = (index: number) =>
    compare
      ? `${compare.first} ${formatPct(values[index] ?? 0)} · ${compare.second} ${formatPct(others?.[index] ?? 0)}`
      : valueAt(index);

  let result: { text: string; up: boolean } | null = null;
  if (measured && compare) {
    const first = between(values[measured.from] ?? 0, values[measured.to] ?? 0);
    const second = between(others?.[measured.from] ?? 0, others?.[measured.to] ?? 0);
    result = {
      text: `${compare.first} ${formatPct(first)} · ${compare.second} ${formatPct(second)}`,
      up: first >= second,
    };
  } else if (measured) {
    result = {
      text: formatResult
        ? formatResult(measured)
        : `${formatChange(measured.change)} · ${formatPct(measured.performancePct)} performance`,
      up: measured.performancePct >= 0,
    };
  }

  const pointerIndex = (event: MouseEvent | PointerEvent): number | null => {
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width <= 0) return null;
    return indexAt((event.clientX - box.left) / box.width, count);
  };

  const pick = (index: number) => {
    setPicked((current) => {
      const [first] = current.filter((i) => i < count);
      return current.length === 1 && first !== undefined ? [first, index] : [index];
    });
  };

  const onClick = (event: MouseEvent<HTMLButtonElement>) => {
    // a click from the keyboard (Enter, Space) has no position: it takes the hover point
    const index = event.detail === 0 ? (hover ?? last) : pointerIndex(event);
    if (index !== null) pick(index);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const step = event.shiftKey ? 10 : 1;
    const from = hover ?? last;
    let to: number | null = null;
    if (event.key === "ArrowLeft") to = Math.max(0, from - step);
    else if (event.key === "ArrowRight") to = Math.min(last, from + step);
    else if (event.key === "Home") to = 0;
    else if (event.key === "End") to = last;
    else if (event.key === "Escape") {
      setPicked([]);
      setHover(null);
      return;
    } else return;
    event.preventDefault();
    setHover(to);
  };

  const hoverAt = hover !== null && hover < count ? positionOf(points, hover, scale) : null;
  const hoverLeftSide = hover !== null && hover / Math.max(1, last) > 0.6;
  const band =
    measured &&
    (() => {
      const left = positionOf(points, measured.from, scale).left;
      const right = positionOf(points, measured.to, scale).left;
      return { left, width: `${(Number.parseFloat(right) - Number.parseFloat(left)).toFixed(2)}%` };
    })();

  let hint = "Click two points on the chart to measure the gain between them.";
  if (marks.length === 1 && markA !== undefined) {
    hint = compare
      ? `From ${when(markA)}. Now click a second point.`
      : `From ${when(markA)} at ${valueAt(markA)}. Now click a second point.`;
  }

  return (
    <>
      <div className="measure">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M4 7v10M20 7v10M4 12h16M8 9l-3 3 3 3M16 9l3 3-3 3" />
        </svg>
        <output aria-live="polite" style={{ display: "contents" }}>
          {measured && result ? (
            <>
              <span>{pointAt(measured.from)}</span>
              <span className="muted">to</span>
              <span>{pointAt(measured.to)}</span>
              <span className={`result ${result.up ? "up" : "down"}`}>{result.text}</span>
              {measureNote ? <span className="muted">{measureNote}</span> : null}
            </>
          ) : (
            <span className="muted">{hint}</span>
          )}
        </output>
        {measured ? (
          <button type="button" className="btn tiny clear" onClick={() => setPicked([])}>
            Clear
          </button>
        ) : null}
      </div>

      <div className="plot-wrap">
        <div className="plot">
          {ticksOf(scale, steps).map((tick) => (
            <div key={tick} className="tick" style={{ top: topOf(tick, scale) }}>
              <span>{formatTick(tick)}</span>
            </div>
          ))}
          {level !== undefined && level > scale.low && level < scale.high ? (
            <div className="level" style={{ top: topOf(level, scale) }} data-testid="level" />
          ) : null}
          <button
            type="button"
            className="plot-area"
            aria-label={`${label} over the selected time range. Click two points to measure the gain between them, or use the arrow keys and Enter.`}
            onClick={onClick}
            onKeyDown={onKeyDown}
            onPointerMove={(event) => {
              const index = pointerIndex(event);
              if (index !== null) setHover(index);
            }}
            onPointerLeave={() => setHover(null)}
            onBlur={() => setHover(null)}
          >
            {band ? <span className="band" style={band} data-testid="measure-band" /> : null}
            <svg viewBox="0 0 1000 260" preserveAspectRatio="none" aria-hidden="true">
              {others ? (
                <path className="line second" d={linePath(others, scale)} />
              ) : (
                <path className="area" d={areaPath(values, scale)} />
              )}
              <path className="line" d={linePath(values, scale)} />
            </svg>
            {dots?.map((index) => (
              <span
                key={index}
                className="buy-dot"
                style={positionOf(points, index, scale)}
                data-testid="buy-dot"
              />
            ))}
            {marks.map((index) => {
              const at = positionOf(points, index, scale);
              return (
                <span key={index} className="layer" data-testid="measure-mark">
                  <span className="mark-line" style={{ left: at.left }} />
                  <span className="mark-dot" style={at} />
                </span>
              );
            })}
            {hover !== null && hoverAt ? (
              <span className="layer">
                <span className="hover-line" style={{ left: hoverAt.left }} />
                <span className="hover-dot" style={hoverAt} />
                <span
                  className="tip"
                  role="tooltip"
                  style={{
                    left: hoverAt.left,
                    transform: `translateX(${hoverLeftSide ? "calc(-100% - 8px)" : "8px"})`,
                  }}
                >
                  {when(hover)} · {bothAt(hover)}
                </span>
              </span>
            ) : null}
          </button>
        </div>
        <div className="plot-ends">
          <span>{startLabel}</span>
          <span>{endLabel}</span>
        </div>
      </div>
    </>
  );
}
