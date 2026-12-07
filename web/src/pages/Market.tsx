import { type PointerEvent, useState } from "react";
import type {
  Calendar,
  EconomyRow,
  Market as MarketData,
  MarketTile,
  Range,
  Region,
} from "../api/client";
import { useCalendar, useMarket, useMarketNews, useMeta } from "../api/hooks";
import { sparkPath } from "../components/chart";
import { NewsList } from "../components/NewsList";
import { RangeButtons } from "../components/RangeButtons";
import { leftOf, linePath, monthAt, scaleOf, stepPath, topOf, WIDTH } from "../components/rates";
import { FILLS, fillOf } from "../components/shades";
import {
  calendarDay,
  calendarMonth,
  dayAndClock,
  dayMonth,
  indexValue,
  level,
  pct,
  pointsChange,
  ratePct,
  rateRange,
  share,
} from "../format";
import { RANGES, WORDS } from "../ranges";

const tone = (value: number) => (value >= 0 ? "up" : "down");

/** Behind a move on this page: markets have a last trading day, not a "today". */
const MOVED: Record<Range, string> = {
  ...WORDS,
  "1D": "on the last trading day",
  "1W": "in the last week",
};

/** When a value is from: a day for a daily value, day and time for a quote. */
function stamp(asOf: string, daily: boolean, now: Date, timeZone: string): string {
  const at = new Date(asOf);
  return daily ? dayMonth(at, timeZone) : dayAndClock(at, now, timeZone);
}

export function Market() {
  const [range, setRange] = useState<Range>("1M");
  const meta = useMeta();
  const market = useMarket(range);
  const calendar = useCalendar();
  const news = useMarketNews();
  const timeZone = meta.data?.timezone ?? "Europe/Berlin";
  const data = market.data;

  return (
    <>
      <div className="page-head" aria-busy={market.isPending}>
        <h1>Market</h1>
        <RangeButtons
          ranges={RANGES}
          range={range}
          onChange={setRange}
          label="Time range for the board and the sectors"
        />
      </div>
      {market.isError && !data ? <p className="error">{market.error.message}</p> : null}
      {data ? (
        <>
          <Board data={data} timeZone={timeZone} />
          {calendar.data ? <EconomyCalendar data={calendar.data} /> : null}
          {news.data ? (
            <section className="card news-card">
              <h2>News that affects everything</h2>
              <NewsList news={news.data} timeZone={timeZone} />
            </section>
          ) : null}
          <Sectors data={data} timeZone={timeZone} />
          <Rates regions={data.rates} />
          <Economy data={data} />
        </>
      ) : null}
    </>
  );
}

// --- the economy calendar ---

/** A calendar day as the API gives it, written Wed 9 Dec. */
function weekday(day: string): string {
  const at = new Date(`${day}T12:00:00Z`);
  const name = new Intl.DateTimeFormat("en-GB", { weekday: "short", timeZone: "UTC" }).format(at);
  return `${name} ${calendarDay(day).replace(/ \d{4}$/, "")}`;
}

function EconomyCalendar({ data }: { data: Calendar }) {
  return (
    <section className="card">
      <h2>Economy calendar</h2>
      {data.available ? (
        <div className="calendar">
          {data.rows.map((row) => (
            <div key={row.id} className="calendar-row">
              {row.day ? (
                <span>
                  <span className="block">{weekday(row.day)}</span>
                  <span className="block tag">{row.time}</span>
                </span>
              ) : (
                <span className="muted">Not announced</span>
              )}
              <i className={row.decision ? "decision" : ""} />
              <span>
                <span className={row.decision ? "block strong" : "block"}>{row.name}</span>
                <span className="block tag">{row.region}</span>
              </span>
              {row.source_url ? (
                <a className="small" href={row.source_url} target="_blank" rel="noreferrer">
                  {row.organisation}
                </a>
              ) : (
                <span className="small muted">{row.organisation}</span>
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

// --- the board ---

function Board({ data, timeZone }: { data: MarketData; timeZone: string }) {
  const now = new Date(data.as_of);
  return (
    <section className="board" aria-label="The board">
      {data.board.map((tile) => (
        <BoardTile key={tile.id} tile={tile} range={data.range} now={now} timeZone={timeZone} />
      ))}
    </section>
  );
}

function BoardTile({
  tile,
  range,
  now,
  timeZone,
}: {
  tile: MarketTile;
  range: Range;
  now: Date;
  timeZone: string;
}) {
  if (tile.value === null || tile.as_of === null) {
    return (
      <div className="board-tile">
        <div className="board-about">
          <div className="board-name">{tile.name}</div>
          <div className="board-what">{tile.what}</div>
          <div className="board-level none">Not available</div>
        </div>
      </div>
    );
  }
  const shown = level(tile.value, tile.prefix, tile.decimals);
  const moved = tile.change_pct === null ? null : pct(tile.change_pct);
  return (
    <div
      className="board-tile"
      title={moved ? `${tile.name}: ${shown}, ${moved} ${MOVED[range]}` : `${tile.name}: ${shown}`}
    >
      <div className="board-about">
        <div className="board-name">{tile.name}</div>
        <div className="board-what">{tile.what}</div>
        <div className="board-level-line">
          <span className="board-level">{shown}</span>
          {tile.change_pct === null ? null : (
            <span className={`board-delta ${tone(tile.change_pct)}`}>{moved}</span>
          )}
        </div>
      </div>
      <div>
        <svg
          className="board-spark"
          viewBox="0 0 100 28"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <path className="board-line" d={sparkPath(tile.spark)} />
        </svg>
        <div className="board-state">
          <i className={tile.live ? "dot ok" : "dot"} />
          {stamp(tile.as_of, tile.daily, now, timeZone)}
        </div>
      </div>
    </div>
  );
}

// --- sectors ---

function Sectors({ data, timeZone }: { data: MarketData; timeZone: string }) {
  const largest = Math.max(...data.sectors.map((s) => Math.abs(s.change_pct ?? 0)), 0);
  return (
    <section className="card">
      <div className="card-head baseline">
        <div className="titled">
          <h2>Sectors</h2>
          {data.sectors_as_of ? (
            <span className="small muted">
              {stamp(data.sectors_as_of, data.sectors_daily, new Date(data.as_of), timeZone)}
            </span>
          ) : null}
        </div>
        <span className="map-legend small muted">
          <span>
            fell
            <span className="swatches">
              {FILLS.map((fill) => (
                <i key={fill} style={{ background: fill }} />
              ))}
            </span>
            rose
          </span>
        </span>
      </div>
      <div className="sector-grid">
        {data.sectors.map((sector) => (
          <div
            key={sector.id}
            className="sector-tile"
            style={{ background: fillOf(sector.change_pct, largest) }}
            title={
              sector.change_pct === null
                ? `${sector.name}: Not available`
                : `${sector.name}: ${pct(sector.change_pct)} ${MOVED[data.range]}`
            }
          >
            <span className="sector-name">{sector.name}</span>
            {sector.change_pct === null ? (
              <span className="sector-move muted">Not available</span>
            ) : (
              <span className="sector-move">{pct(sector.change_pct)}</span>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

// --- rates and inflation ---

function Rates({ regions }: { regions: Region[] }) {
  return (
    <section className="card">
      <div className="card-head baseline">
        <h2>Rates and inflation</h2>
        <div className="rates-legend">
          <span>
            <i className="rate" />
            Policy rate
          </span>
          <span>
            <i className="inflation" />
            Inflation
          </span>
        </div>
      </div>
      <div className="regions">
        {regions.map((region) => (
          <RegionPlot key={region.id} region={region} />
        ))}
      </div>
    </section>
  );
}

const TARGET = 2;

function RegionPlot({ region }: { region: Region }) {
  const [hover, setHover] = useState<number | null>(null);
  const months = region.months;
  const count = months.length;
  const rate = months.map((m) => m.rate);
  // where the central bank sets a range, the lower end; the rate is the upper end
  const rateLow = months.map((m) => m.rate_low);
  const inflation = months.map((m) => m.inflation);
  const scale = scaleOf(rate, rateLow, inflation);
  const hovered = hover === null ? undefined : months[hover];
  const last = months[count - 1];

  const move = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width > 0) setHover(monthAt((event.clientX - box.left) / box.width, count));
  };

  const shown = hovered
    ? { rate: hovered.rate, low: hovered.rate_low }
    : { rate: region.rate?.value ?? null, low: region.rate_low?.value ?? null };
  const rateText = (value: number, low: number | null) =>
    low === null ? ratePct(value) : rateRange(low, value);

  const said = [
    region.rate
      ? `policy rate ${rateText(region.rate.value, region.rate_low?.value ?? null)}`
      : null,
    region.inflation ? `inflation ${share(region.inflation.value)}` : null,
  ].filter(Boolean);

  return (
    <div className="region">
      <div>
        <h3>{region.name}</h3>
        <div className="small muted">{region.bank}</div>
      </div>
      <div className="readout">
        <div>
          <div className="readout-label">{hovered ? "In" : "Now"}</div>
          <div className="readout-when">
            {hovered ? calendarMonth(hovered.month) : last ? calendarMonth(last.month, true) : ""}
          </div>
        </div>
        <Read
          label="Policy rate"
          look="rate"
          value={shown.rate}
          format={(value) => rateText(value, shown.low)}
          date={hovered || !region.rate ? null : calendarDay(region.rate.day)}
        />
        <Read
          label="Inflation"
          value={hovered ? hovered.inflation : (region.inflation?.value ?? null)}
          format={share}
          date={hovered || !region.inflation ? null : calendarMonth(region.inflation.day)}
        />
      </div>
      <div className="rates-plot">
        <div className="rates-axis">
          {scale.ticks.map((tick) => (
            <span key={tick} style={{ top: topOf(tick, scale) }}>
              {tick}%
            </span>
          ))}
        </div>
        <div
          className="rates-area"
          role="img"
          aria-label={`${region.name}: ${said.join(" and ") || "not available"}, with ${count} months of history.`}
          onPointerMove={move}
          onPointerLeave={() => setHover(null)}
        >
          {scale.ticks.map((tick) => (
            <span key={tick} className="rates-grid" style={{ top: topOf(tick, scale) }} />
          ))}
          <span className="rates-target" style={{ top: topOf(TARGET, scale) }} />
          <span className="rates-target-label" style={{ top: topOf(TARGET, scale) }}>
            {TARGET}% target
          </span>
          <svg viewBox={`0 0 ${WIDTH} 200`} preserveAspectRatio="none" aria-hidden="true">
            <path className="rates-inflation" d={linePath(inflation, scale)} />
            <path className="rates-rate" d={stepPath(rate, scale)} />
            {rateLow.some((value) => value !== null) ? (
              <path className="rates-rate" d={stepPath(rateLow, scale)} />
            ) : null}
          </svg>
          {hover === null ? null : (
            <span className="rates-hover" style={{ left: leftOf(hover, count) }} />
          )}
        </div>
        <span />
        <div className="rates-years">
          {months.map((m, i) =>
            m.month.slice(5, 7) === "01" ? (
              <span key={m.month} style={{ left: leftOf(i, count) }}>
                {m.month.slice(0, 4)}
              </span>
            ) : null,
          )}
        </div>
      </div>
    </div>
  );
}

function Read({
  label,
  value,
  format,
  date,
  look = "",
}: {
  label: string;
  value: number | null;
  format: (value: number) => string;
  date: string | null;
  look?: string;
}) {
  return (
    <div>
      <div className="readout-label">{label}</div>
      {value === null ? (
        <div className="readout-value none">Not available</div>
      ) : (
        <div className={`readout-value ${look}`}>{format(value)}</div>
      )}
      <div className="readout-date">{date}</div>
    </div>
  );
}

// --- the economy ---

function Economy({ data }: { data: MarketData }) {
  return (
    <section className="card">
      <h2>The economy</h2>
      <div className="economy">
        {data.economy.map((block) => (
          <div key={block.name} className="economy-block">
            <div className="economy-head">
              <h3>{block.name}</h3>
              <span className="economy-right">Latest</span>
              <span className="economy-right">On a year ago</span>
              <span>3 years</span>
            </div>
            {block.rows.map((row) => (
              <EconomyLine key={row.id} row={row} region={block.name} />
            ))}
          </div>
        ))}
      </div>
    </section>
  );
}

function EconomyLine({ row, region }: { row: EconomyRow; region: string }) {
  const percent = row.unit === "percent";
  const value = row.latest ? (percent ? share : indexValue)(row.latest.value) : null;
  const change =
    row.change_on_year === null
      ? null
      : pointsChange(row.change_on_year, percent ? "pts" : "points");
  return (
    <div
      className="economy-row"
      title={
        value && row.latest
          ? `${region}, ${row.label}: ${value} for ${calendarMonth(row.latest.day)}${change ? `, ${change} on a year ago` : ""}`
          : undefined
      }
    >
      <span>
        <span className="block">{row.label}</span>
        <span className="block tag">{row.what}</span>
      </span>
      {value && row.latest ? (
        <span className="economy-right">
          <span className="block economy-value">{value}</span>
          <span className="block tag">{calendarMonth(row.latest.day)}</span>
        </span>
      ) : (
        <span className="economy-right muted">Not available</span>
      )}
      <span className="economy-right economy-change">{change ?? "Not available"}</span>
      <svg
        className="economy-spark"
        viewBox="0 0 100 28"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <path className="board-line" d={sparkPath(row.spark)} />
      </svg>
    </div>
  );
}
