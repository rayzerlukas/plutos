import { Link } from "react-router";
import type { Read } from "../api/client";
import { amount, calendarDay } from "../format";
import { figure } from "./FigureLine";
import { barHeights, changedLines } from "./reads";

/** What the reads job stored about a company, as the three cards of its page: the same
 * for a company held and for one that is only watched. */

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

export function LatestRead({ read }: { read: Read }) {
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

export function Outlook({ read }: { read: Read }) {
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

export function Connected({ read }: { read: Read }) {
  return (
    <section className="card">
      <h2>Connected positions</h2>
      {!read.available ? (
        <div className="empty-row">Not available</div>
      ) : read.connections.length === 0 ? (
        <div className="empty-row">
          {read.watched
            ? "No ties to your holdings in this report"
            : "No ties to your other holdings in this report"}
        </div>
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
