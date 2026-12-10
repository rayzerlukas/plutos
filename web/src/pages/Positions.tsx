import { useState } from "react";
import { Link } from "react-router";
import type { PositionRow, Positions as PositionsData, Range, Together } from "../api/client";
import { usePositions } from "../api/hooks";
import { RangeButtons } from "../components/RangeButtons";
import { Sparkline } from "../components/Sparkline";
import { FILLS, fillOf, shadeOf } from "../components/shades";
import { squarify } from "../components/treemap";
import { Watchlist } from "../components/Watchlist";
import { eur, pct, share, signedEur } from "../format";
import { HEADS, RANGES, WORDS } from "../ranges";

const tone = (value: number) => (value >= 0 ? "up" : "down");
const KINDS = { company: "Company", fund: "Fund", bitcoin: "Bitcoin" } as const;

export function Positions() {
  const [range, setRange] = useState<Range>("6M");
  const held = usePositions(range);
  const data = held.data;
  const count = data?.positions.length ?? 0;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Positions</h1>
          {data?.available ? (
            <p className="page-sub">
              {count} {count === 1 ? "position" : "positions"} worth {eur(data.net_worth)}
            </p>
          ) : null}
        </div>
        {data?.available ? (
          <RangeButtons
            ranges={RANGES}
            range={range}
            onChange={setRange}
            label="Time range for the whole page"
          />
        ) : null}
      </div>
      {held.isError && !data ? <p className="error">{held.error.message}</p> : null}
      {data && !data.available ? (
        <section className="card">
          <div className="big-number none">Not available</div>
        </section>
      ) : null}
      {data?.available ? <Plots data={data} /> : null}
      {data ? <Watchlist range={range} /> : null}
    </>
  );
}

function Plots({ data }: { data: PositionsData }) {
  return (
    <>
      <Where data={data} />
      <div className="pair">
        <Spread data={data} />
        <Moved data={data} />
      </div>
      <Paid data={data} />
      <MovesTogether together={data.together} />
    </>
  );
}

// --- where the money sits ---

const MAP_WIDTH = 1000;
const MAP_HEIGHT = 450;
function Where({ data }: { data: PositionsData }) {
  const largest = Math.max(...data.positions.map((p) => Math.abs(p.change_pct ?? 0)), 0);
  const tiles = squarify(data.positions, (p) => p.value ?? 0, MAP_WIDTH, MAP_HEIGHT);
  const spread = data.concentration;
  const count = tiles.length;
  return (
    <section className="card">
      <div className="card-head baseline">
        <h2>Where the money sits</h2>
        <div className="map-legend small muted">
          <span>{HEADS[data.range]}</span>
          <span>
            fell
            <span className="swatches">
              {FILLS.map((fill) => (
                <i key={fill} style={{ background: fill }} />
              ))}
            </span>
            rose
          </span>
        </div>
      </div>
      <div className="where">
        <div className="treemap">
          {tiles.map(({ item: p, x, y, w, h }) => {
            const big = w >= 120 && h >= 70;
            const small = !big && w >= 50 && h >= 34;
            const sharePct = p.share_pct === null ? "" : share(p.share_pct);
            const change = p.change_pct === null ? "" : pct(p.change_pct);
            const tip = [
              `${p.name}: ${eur(p.value ?? 0)}`,
              sharePct ? `${sharePct} of your net worth` : "",
              change ? `${change} ${WORDS[data.range]}` : "",
            ]
              .filter(Boolean)
              .join(", ");
            return (
              <Link
                key={p.isin}
                to={`/positions/${p.isin}`}
                className={`map-tile ${big ? "big" : small ? "small" : ""}`}
                title={tip}
                aria-label={tip}
                style={{
                  left: `${((x / MAP_WIDTH) * 100).toFixed(3)}%`,
                  top: `${((y / MAP_HEIGHT) * 100).toFixed(3)}%`,
                  width: `${((w / MAP_WIDTH) * 100).toFixed(3)}%`,
                  height: `${((h / MAP_HEIGHT) * 100).toFixed(3)}%`,
                  background: fillOf(p.change_pct, largest),
                }}
              >
                {big ? (
                  <>
                    <span className="name">{p.name}</span>
                    <span className="figures">
                      {[sharePct, change].filter(Boolean).join(" · ")}
                    </span>
                  </>
                ) : small ? (
                  <span className="ticker">{p.ticker}</span>
                ) : null}
              </Link>
            );
          })}
        </div>
        {spread ? (
          <div className="stats">
            <Stat label="Largest position" value={share(spread.largest_pct)} sub={spread.largest} />
            <Stat
              label="Three largest"
              value={share(spread.three_largest_pct)}
              sub={spread.three_largest.join(", ")}
            />
            <Stat
              label="Spread like"
              value={`${spread.equal_positions.toFixed(1)} equal positions`}
              sub={`${count} ${count === 1 ? "position" : "positions"}, weighted by size`}
            />
            {data.largest_sector ? (
              <Stat
                label="Largest sector"
                value={share(data.largest_sector.share_pct)}
                sub={`${data.largest_sector.label}, ${data.largest_sector.members.length} ${
                  data.largest_sector.members.length === 1 ? "position" : "positions"
                }`}
              />
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="stat">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      <div className="label">{sub}</div>
    </div>
  );
}

// --- how it is spread ---

const BYS = ["Sector", "Country", "Currency", "Kind", "Company size"] as const;

function Spread({ data }: { data: PositionsData }) {
  const [by, setBy] = useState<(typeof BYS)[number]>("Sector");
  const parts = {
    Sector: data.by_sector,
    Country: data.by_country,
    Currency: data.by_currency,
    Kind: data.by_kind,
    "Company size": data.by_size,
  }[by];
  const largest = Math.max(...parts.map((p) => p.value), 0);
  return (
    <section className="card table-card">
      <div className="card-head">
        <h2>How it is spread</h2>
        <fieldset className="button-row" aria-label="Spread by">
          {BYS.map((b) => (
            <button
              key={b}
              type="button"
              className="btn plain"
              aria-pressed={b === by}
              onClick={() => setBy(b)}
            >
              {b}
            </button>
          ))}
        </fieldset>
      </div>
      <div>
        {parts.map((part) => (
          <div
            key={part.label}
            className="spread-row"
            title={`${part.label}: ${eur(part.value)}, ${share(part.share_pct)} of your net worth`}
          >
            <span>
              <span className="strong block">{part.label}</span>
              <span className="tag block">{part.members.join(", ")}</span>
            </span>
            <span className="bar">
              <i style={{ width: `${largest ? Math.max(1, (part.value / largest) * 100) : 0}%` }} />
            </span>
            <span className="pct">{share(part.share_pct)}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

// --- what moved your net worth ---

function Moved({ data }: { data: PositionsData }) {
  const known = data.positions
    .filter((p): p is PositionRow & { moved: number } => p.moved !== null)
    .sort((a, b) => b.moved - a.moved);
  const unknown = data.positions.filter((p) => p.moved === null);
  const largest = Math.max(...known.map((p) => Math.abs(p.moved)), 0) || 1;
  return (
    <section className="card table-card">
      <div className="card-head baseline">
        <h2>What moved your net worth</h2>
        <span className="small muted">{HEADS[data.range]}</span>
      </div>
      <p className="lead">
        {data.moved === null ? (
          <span className="muted">Not available</span>
        ) : (
          <>
            <span className={`figure ${tone(data.moved)}`}>{signedEur(data.moved)}</span> from price
            moves
          </>
        )}
      </p>
      <div>
        {known.map((p) => {
          const width = Math.max(0.6, (Math.abs(p.moved) / largest) * 50);
          const up = p.moved >= 0;
          return (
            <div key={p.isin} className="move-row">
              <Link className="name" to={`/positions/${p.isin}`}>
                {p.name}
              </Link>
              <span className="bar">
                <span className="zero" />
                <i
                  className={up ? "rise" : "fall"}
                  style={{
                    left: up ? "50%" : `${(50 - width).toFixed(2)}%`,
                    width: `${width.toFixed(2)}%`,
                  }}
                />
              </span>
              <span className={`amount ${tone(p.moved)}`}>{signedEur(p.moved)}</span>
            </div>
          );
        })}
        {unknown.map((p) => (
          <div key={p.isin} className="move-row">
            <Link className="name" to={`/positions/${p.isin}`}>
              {p.name}
            </Link>
            <span className="bar">
              <span className="zero" />
            </span>
            <span className="amount muted">Not available</span>
          </div>
        ))}
      </div>
    </section>
  );
}

// --- paid and worth now ---

function Paid({ data }: { data: PositionsData }) {
  const largest = Math.max(...data.positions.map((p) => p.value ?? 0), 0) || 1;
  return (
    <section className="card table-card">
      <div className="card-head baseline">
        <h2>Paid and worth now</h2>
        <div className="legend">
          <span>
            <i className="worth" />
            Worth now
          </span>
          <span>
            <i className="paid" />
            What you paid
          </span>
        </div>
      </div>
      <div className="scroll-x">
        <div className="table paid">
          <div className="head">
            <span>Position</span>
            <span>Sector</span>
            <span className="right">Paid</span>
            <span>Paid against worth</span>
            <span className="right">Worth now</span>
            <span className="right">Gain since buying</span>
            <span>{HEADS[data.range]}</span>
            <span className="right">Change</span>
          </div>
          {data.positions.map((p) => (
            <Link key={p.isin} className="row" to={`/positions/${p.isin}`}>
              <span>
                <span className="strong">{p.name}</span> <span className="tag">{p.ticker}</span>
              </span>
              <span className="muted">
                {p.kind === "company" ? (p.sector ?? "Not available") : KINDS[p.kind]}
              </span>
              <span className={p.paid === null ? "right muted" : "right"}>
                {p.paid === null ? "Not available" : eur(p.paid)}
              </span>
              <span className="against">
                {p.value !== null ? <i style={{ width: `${(p.value / largest) * 100}%` }} /> : null}
                {p.paid !== null ? (
                  <b style={{ left: `calc(${Math.min(100, (p.paid / largest) * 100)}% - 1px)` }} />
                ) : null}
              </span>
              <span className={p.value === null ? "right muted" : "right"}>
                {p.value === null ? "no price" : eur(p.value)}
              </span>
              {p.gain === null || p.gain_pct === null ? (
                <span className="right muted">Not available</span>
              ) : (
                <span className={`right strong ${tone(p.gain)}`}>
                  {signedEur(p.gain)} ({pct(p.gain_pct)})
                </span>
              )}
              {p.change_pct === null ? (
                <>
                  <span />
                  <span className="right muted">Not available</span>
                </>
              ) : (
                <>
                  <Sparkline values={p.spark} />
                  <span className={`right strong ${tone(p.change_pct)}`}>{pct(p.change_pct)}</span>
                </>
              )}
            </Link>
          ))}
          <div className="row total">
            <span>All positions</span>
            <span />
            <span className={data.paid === null ? "right muted" : "right"}>
              {data.paid === null ? "Not available" : eur(data.paid)}
            </span>
            <span />
            <span className="right">{eur(data.net_worth)}</span>
            {data.gain === null || data.gain_pct === null ? (
              <span className="right muted">Not available</span>
            ) : (
              <span className={`right ${tone(data.gain)}`}>
                {signedEur(data.gain)} ({pct(data.gain_pct)})
              </span>
            )}
            <span />
            <span />
          </div>
        </div>
      </div>
    </section>
  );
}

// --- what moves together ---

function MovesTogether({ together }: { together: Together | null }) {
  const known = together?.matrix.some((row) => row.some((v) => v !== null)) ?? false;
  const columns = {
    gridTemplateColumns: `60px repeat(${together?.tickers.length ?? 0}, minmax(0, 1fr))`,
  };
  return (
    <section className="card">
      <div className="card-head baseline">
        <h2>What moves together</h2>
        {together && known ? (
          <div className="heat-legend small muted">
            <span>0, moves on its own</span>
            <span className="swatches wide">
              {[0, 0.25, 0.5, 0.75, 1].map((t) => (
                <i key={t} style={{ background: shadeOf(t).background }} />
              ))}
            </span>
            <span>1, moves as one</span>
          </div>
        ) : null}
      </div>
      {!together || !known ? (
        <div className="muted">Not available</div>
      ) : (
        <>
          {together.most.length === 2 && together.most_value !== null ? (
            <p className="lead">
              {together.most[0]} and {together.most[1]} move most alike (
              {together.most_value.toFixed(2)}).
              {together.least ? ` ${together.least} moves least with the rest.` : ""} Daily price
              moves over the last year.
            </p>
          ) : null}
          <div className="scroll-x">
            <div className="heat" style={{ minWidth: `${60 + together.tickers.length * 65}px` }}>
              <div className="heat-row" style={columns}>
                <span />
                {together.tickers.map((ticker) => (
                  <span key={ticker} className="col">
                    {ticker}
                  </span>
                ))}
              </div>
              {together.tickers.map((ticker, i) => (
                <div key={ticker} className="heat-row" style={columns}>
                  <span className="rowhead">{ticker}</span>
                  {together.tickers.map((other, j) => {
                    const value = together.matrix[i]?.[j] ?? null;
                    if (i === j) return <span key={other} className="cell self" title={ticker} />;
                    if (value === null) {
                      return (
                        <span
                          key={other}
                          className="cell none"
                          title={`${ticker} and ${other}: Not available`}
                        />
                      );
                    }
                    return (
                      <span
                        key={other}
                        className="cell"
                        title={`${ticker} and ${other}: ${value.toFixed(2)}`}
                        style={shadeOf(value)}
                      >
                        {value.toFixed(2)}
                      </span>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
