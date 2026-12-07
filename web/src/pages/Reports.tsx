// The Reports page: every company held with its newest quarterly report, the read the
// reads job wrote of it, and how each company stood against its own guidance. Every
// statement of a read carries the words of the document it rests on; they show when the
// pointer rests on it.
import { Link, useParams } from "react-router";
import type { Kept, Lane, Read, Reports as ReportsData, Verdict } from "../api/client";
import { useMeta, useRead, useReports } from "../api/hooks";
import { sparkPath } from "../components/chart";
import { FigureLine, figure } from "../components/FigureLine";
import {
  addDays,
  bandOf,
  dayShare,
  KEPT,
  monthStarts,
  reactionPlot,
  VERDICTS,
} from "../components/reads";
import {
  amount,
  calendarDay,
  calendarMonth,
  clock,
  pct,
  percent,
  share,
  signedEur,
} from "../format";

const tone = (value: number) => (value >= 0 ? "up" : "down");
const VERDICT_TONE: Record<Verdict, string> = {
  more: "up",
  as_said: "flat",
  short: "down",
  none: "muted",
};

/** The time line of the lanes: from 55 days back to 98 days ahead, as in the mockup. */
const BACK = 55;
const SPAN = 153;

const left = (share: number) => `${(share * 100).toFixed(2)}%`;
const shortDay = (day: string) => calendarDay(day).replace(/ \d{4}$/, "");

export function Reports() {
  const { isin } = useParams();
  const reports = useReports();
  const data = reports.data;
  // the company picked, or the first one that has a read
  const chosen =
    isin ?? data?.lanes.find((lane) => lane.has_read)?.isin ?? data?.lanes[0]?.isin ?? undefined;
  return (
    <>
      <div className="page-head" aria-busy={reports.isPending}>
        <h1>Reports</h1>
      </div>
      {reports.isError && !data ? <p className="error">{reports.error.message}</p> : null}
      {data ? (
        data.lanes.length === 0 ? (
          <section className="card">
            <div className="big-number none">Not available</div>
          </section>
        ) : (
          <>
            <Season data={data} chosen={chosen} />
            {chosen ? <TheRead isin={chosen} /> : null}
            <Record data={data} />
          </>
        )
      ) : null}
    </>
  );
}

// --- this season ---

function Mark({ verdict, long = false }: { verdict: Verdict; long?: boolean }) {
  const words = VERDICTS[verdict];
  return (
    <>
      <span aria-hidden="true" className={VERDICT_TONE[verdict]}>
        {words.symbol}
      </span>
      {long ? words.long : words.short}
    </>
  );
}

function Season({ data, chosen }: { data: ReportsData; chosen: string | undefined }) {
  const season = data.season;
  const start = addDays(data.today, -BACK);
  const months = monthStarts(start, SPAN);
  const at = (day: string) => dayShare(day, start, SPAN);
  return (
    <section className="card">
      <div className="card-head baseline">
        <h2>This season</h2>
        <div className="legend">
          <span>
            <i className="lane-read" />
            Read ready
          </span>
          <span>
            <i className="lane-next" />
            Next report
          </span>
          <span>
            <i className="lane-today" />
            Today
          </span>
        </div>
      </div>
      <div className="season-tiles">
        <div>
          <div className="label">Reports read</div>
          <div className="value">
            {season.read} of {season.companies}
          </div>
        </div>
        <div>
          <div className="label">Kept or beat their own guidance</div>
          <div className={season.with_guidance ? "value" : "value none"}>
            {season.with_guidance ? `${season.kept} of ${season.with_guidance}` : "Not available"}
          </div>
        </div>
        <div>
          <div className="label">Next report</div>
          <div className={season.next ? "value" : "value none"}>
            {season.next?.name ?? "Not announced"}
          </div>
          <div className="sub">{season.next_day ? calendarDay(season.next_day) : null}</div>
        </div>
      </div>
      <div className="scroll-x">
        <div className="lanes">
          <div className="lane lane-head">
            <span>Company</span>
            <span className="lane-line">
              {months.map((month) => (
                <span key={month} style={{ left: left(at(month)) }}>
                  {calendarMonth(month).slice(0, 3)}
                </span>
              ))}
            </span>
            <span>Last report</span>
            <span className="right">Next day</span>
            <span className="right">Your euros</span>
            <span>Next report</span>
          </div>
          {data.lanes.map((lane) => (
            <LaneRow
              key={lane.isin}
              lane={lane}
              on={lane.isin === chosen}
              months={months.map(at)}
              today={at(data.today)}
              at={at}
            />
          ))}
        </div>
      </div>
    </section>
  );
}

function LaneRow({
  lane,
  on,
  months,
  today,
  at,
}: {
  lane: Lane;
  on: boolean;
  months: number[];
  today: number;
  at: (day: string) => number;
}) {
  const last = lane.last_report ? at(lane.last_report) : null;
  const next = lane.next_report.day ? at(lane.next_report.day) : null;
  const inside = (share: number | null): share is number =>
    share !== null && share >= 0 && share <= 1;
  return (
    <Link
      className="lane"
      to={`/reports/${lane.isin}`}
      aria-current={on ? "true" : undefined}
      title={`Open the read for ${lane.name}`}
    >
      <span>
        <span className="block strong">{lane.name}</span>
        <span className="block tag">
          {[
            lane.ticker,
            lane.watched
              ? "Watchlist"
              : lane.share_pct === null
                ? null
                : `${share(lane.share_pct)} of net worth`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </span>
      <span className="lane-line">
        <i className="rule" />
        {months.map((month) => (
          <i key={month} className="month" style={{ left: left(month) }} />
        ))}
        <i className="today" style={{ left: left(today) }} />
        {inside(last) ? (
          <i className={lane.has_read ? "read" : "read waiting"} style={{ left: left(last) }} />
        ) : null}
        {inside(next) ? <i className="next" style={{ left: left(next) }} /> : null}
      </span>
      <span>
        {lane.last_report ? (
          <>
            <span className="block">{shortDay(lane.last_report)}</span>
            <span className="block tag lane-word">
              {lane.word ? <Mark verdict={lane.word} /> : "No read"}
            </span>
          </>
        ) : (
          <span className="muted">Not available</span>
        )}
      </span>
      {lane.next_day_pct === null ? (
        <span />
      ) : (
        <span className={`right ${tone(lane.next_day_pct)}`}>{pct(lane.next_day_pct)}</span>
      )}
      {lane.position_eur === null || lane.next_day_pct === null ? (
        <span />
      ) : (
        <span className={`right ${tone(lane.next_day_pct)}`}>{signedEur(lane.position_eur)}</span>
      )}
      <span className={lane.next_report.day ? "" : "muted"}>
        {lane.next_report.day
          ? calendarDay(lane.next_report.day)
          : lane.next_report.available
            ? "Not announced"
            : "Not available"}
      </span>
    </Link>
  );
}

// --- the read ---

function TheRead({ isin }: { isin: string }) {
  const meta = useMeta();
  const read = useRead(isin);
  const timeZone = meta.data?.timezone ?? "Europe/Berlin";
  const data = read.data;
  if (!data) {
    return (
      <section className="card" aria-busy={read.isPending}>
        {read.isError ? <div className="big-number none">Not available</div> : null}
      </section>
    );
  }
  const written = data.written_at ? new Date(data.written_at) : null;
  return (
    <section className="card read" aria-label={`The read of ${data.name}`}>
      <div className="read-head">
        <div>
          <div className="small muted">
            The read{data.period_end ? ` · quarter to ${calendarDay(data.period_end)}` : ""}
          </div>
          <h2 className="read-name">{data.name}</h2>
          <div className="read-links">
            {data.word ? (
              <span className="word-pill">
                <Mark verdict={data.word} long />
              </span>
            ) : null}
            <Link
              className="small"
              to={`/${data.watched ? "watchlist" : "positions"}/${data.isin}`}
            >
              {data.watched ? "Open the watchlist page" : "Open the position page"}
            </Link>
          </div>
        </div>
        {data.available ? (
          <ol className="trail">
            {data.results_out ? (
              <li>
                <i />
                <span>
                  <Source href={data.results_url}>Results out</Source> {shortDay(data.results_out)}
                </span>
              </li>
            ) : null}
            {data.report_filed ? (
              <li>
                <i />
                <span>
                  <Source href={data.report_url}>Full report filed</Source>{" "}
                  {shortDay(data.report_filed)}
                </span>
              </li>
            ) : null}
            {written ? (
              <li>
                <i />
                <span>
                  <b>Read written</b> {shortDay(data.written_at?.slice(0, 10) ?? "")},{" "}
                  {clock(written, timeZone)}
                </span>
              </li>
            ) : null}
            {data.results_out && !data.report_filed ? (
              <li className="open">
                <i />
                <span>Full report not filed yet</span>
              </li>
            ) : null}
          </ol>
        ) : null}
      </div>
      {data.available && data.verdict ? <Body data={data} /> : <NotRead data={data} />}
    </section>
  );
}

/** A link to one of the two documents at SEC EDGAR, or plain words without an address. */
function Source({ href, children }: { href: string | null | undefined; children: string }) {
  return href ? (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ) : (
    <b>{children}</b>
  );
}

function NotRead({ data }: { data: Read }) {
  const next = data.next_report;
  return (
    <>
      <div className="big-number none">Not available</div>
      {next?.available ? (
        <div className="small muted">
          Next report: {next.day ? calendarDay(next.day) : "Not announced"}
        </div>
      ) : null}
    </>
  );
}

function Body({ data }: { data: Read }) {
  const currency = data.currency ?? null;
  return (
    <>
      <p className="read-verdict" title={data.verdict?.quote}>
        {data.verdict?.text}
      </p>

      <div className="read-pair">
        <div className="read-main">
          <h3 className="caps">Did they do what they said?</h3>
          {data.kept.length ? (
            data.kept.map((check) => <Check key={check.label} check={check} currency={currency} />)
          ) : (
            <p className="dashed">{data.word === "none" ? "No guidance" : "Not available"}</p>
          )}
        </div>
        <div className="read-side">
          <h3 className="caps">What it did to the price and to you</h3>
          <Reacted data={data} />
        </div>
      </div>

      <div className="read-pair ruled">
        <div className="read-main">
          <h3 className="caps">The numbers</h3>
          <Rows rows={data.numbers} currency={currency} />
        </div>
        <div className="read-side">
          <h3 className="caps">Where the revenue came from</h3>
          {data.segments.length ? (
            <div>
              <div className="segment segment-head">
                <span>Business</span>
                <span />
                <span className="right">Revenue</span>
                <span className="right">Year ago</span>
              </div>
              {data.segments.map((segment) => (
                <div key={segment.name} className="segment" title={segment.quote}>
                  <span className="soft">{segment.name}</span>
                  <span className="segment-bar">
                    <i style={{ width: `${Math.max(1, segment.share_pct).toFixed(1)}%` }} />
                  </span>
                  <span className="right">{amount(segment.revenue, currency)}</span>
                  {segment.change_pct === null ? (
                    <span className="right muted">Not reported</span>
                  ) : (
                    <span className={`right ${tone(segment.change_pct)}`}>
                      {pct(segment.change_pct)}
                    </span>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <p className="dashed">Not reported</p>
          )}
          <h3 className="caps gap">Largest customers</h3>
          {data.customers ? (
            <Customers
              largest={data.customers.largest_pct}
              three={data.customers.three_largest_pct}
              quote={data.customers.quote}
            />
          ) : (
            <p className="dashed">Not reported</p>
          )}
        </div>
      </div>

      <div className="read-pair ruled">
        <div className="read-main">
          <h3 className="caps">Cash, debt and payouts</h3>
          <Rows rows={data.money} currency={currency} />
          <h3 className="caps gap">One-off items</h3>
          {data.one_offs.length ? (
            <div className="plain-rows">
              {data.one_offs.map((item) => (
                <div key={item.label} title={item.quote}>
                  <span className="soft">{item.label}</span>
                  <span className={tone(item.amount)}>
                    {item.amount >= 0 ? "+" : ""}
                    {amount(item.amount, currency)}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="dashed">None reported</p>
          )}
        </div>
        <div className="read-side">
          <h3 className="caps">Orders already signed</h3>
          {data.orders ? (
            <>
              <div className="orders">
                <div>
                  <span className="orders-value">
                    {data.orders.row.value === null
                      ? "Not available"
                      : amount(data.orders.row.value, currency)}
                  </span>{" "}
                  {data.orders.row.change?.value !== null &&
                  data.orders.row.change?.value !== undefined ? (
                    <span className={data.orders.row.change.tone ?? "flat"}>
                      {pct(data.orders.row.change.value)}
                    </span>
                  ) : null}
                </div>
                <svg viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true">
                  <path className="board-line" d={sparkPath(data.orders.row.trend)} />
                </svg>
              </div>
              {data.orders.quarters === null ? null : (
                <div className="small muted">
                  {data.orders.quarters.toFixed(1)} quarters of revenue
                </div>
              )}
            </>
          ) : (
            <p className="dashed">Not reported</p>
          )}
          <h3 className="caps gap">Insiders since the last report</h3>
          <div className="plain-rows">
            <div>
              <span className="soft">Filings at SEC EDGAR</span>
              <span>{data.insider_filings ?? "Not available"}</span>
            </div>
          </div>
        </div>
      </div>

      <div className="read-block">
        <h3 className="caps">Forecast, in the company’s words</h3>
        <dl className="forecast">
          {data.guidance.map((range) => (
            <div key={range.label} title={range.quote ?? undefined}>
              <dt>{range.label}</dt>
              {range.low === null || range.high === null ? (
                <dd className="muted">Not reported</dd>
              ) : (
                <dd>
                  {figure(range.unit, range.low, currency)} to{" "}
                  {figure(range.unit, range.high, currency)}
                </dd>
              )}
            </div>
          ))}
          {data.outlook.map((item) => (
            <div key={item.label} title={item.quote ?? undefined}>
              <dt>{item.label}</dt>
              {item.text === null ? <dd className="muted">Not reported</dd> : <dd>{item.text}</dd>}
            </div>
          ))}
        </dl>
      </div>

      <div className="read-block">
        <h3 className="caps">The reading</h3>
        <p className="reading">
          {data.reading.map((sentence) => (
            <span key={sentence.text} title={sentence.quote}>
              {sentence.text}{" "}
            </span>
          ))}
        </p>
      </div>
    </>
  );
}

function Rows({ rows, currency }: { rows: Read["numbers"]; currency: string | null }) {
  if (rows.length === 0) return <p className="dashed">Not available</p>;
  return (
    <div className="read-rows">
      <div className="figure-row figure-head">
        <span>Figure</span>
        <span>Latest</span>
        <span>On a year ago</span>
        <span>8 quarters</span>
      </div>
      {rows.map((row) => (
        <FigureLine key={row.id} row={row} currency={currency} />
      ))}
    </div>
  );
}

function Check({ check, currency }: { check: Kept; currency: string | null }) {
  const text = (value: number) =>
    check.unit === "money" ? amount(value, currency) : percent(value);
  const said = `${text(check.low)} to ${text(check.high)}`;
  const band = bandOf(check.low, check.high, check.did);
  const words = KEPT[check.verdict];
  return (
    <div className="check" title={check.quote}>
      <span className="strong">{check.label}</span>
      <span>
        <span
          className="check-line"
          role="img"
          aria-label={`${check.label}: said ${said}, did ${text(check.did)}`}
        >
          <i className="rule" />
          <i className="band" style={{ left: band.left, width: band.width }} />
          <i className={`mark ${words.tone}`} style={{ left: band.mark }} />
        </span>
        <span className="block small muted">
          Said {said} · did <span className="did">{text(check.did)}</span>
        </span>
      </span>
      <span className="check-word">
        <span aria-hidden="true" className={words.tone}>
          {words.symbol}
        </span>
        {words.word}
      </span>
    </div>
  );
}

function Reacted({ data }: { data: Read }) {
  const reaction = data.reaction;
  if (!reaction) return <p className="dashed">Not available</p>;
  const plot = reactionPlot(reaction);
  const move = tone(reaction.next_day_pct);
  return (
    <>
      <div className="reacted">
        <div>
          <div className="small muted">Next day</div>
          <div className={`reacted-value ${move}`}>{pct(reaction.next_day_pct)}</div>
        </div>
        <div>
          <div className="small muted">Your position</div>
          {reaction.position_eur === null ? (
            <div className="reacted-value none">Not held</div>
          ) : (
            <div className={`reacted-value ${move}`}>{signedEur(reaction.position_eur)}</div>
          )}
        </div>
        <div>
          <div className="small muted">Since the report</div>
          <div className={`reacted-value ${tone(reaction.since_pct)}`}>
            {pct(reaction.since_pct)}
          </div>
        </div>
      </div>
      <div
        className="reacted-plot"
        role="img"
        aria-label={`${data.name} share price around the report. Next day ${pct(reaction.next_day_pct)}, since the report ${pct(reaction.since_pct)}.`}
      >
        {plot.before ? <i className="at" style={{ left: plot.before.left }} /> : null}
        <svg viewBox="0 0 200 100" preserveAspectRatio="none" aria-hidden="true">
          <path d={plot.path} />
        </svg>
        {plot.before ? (
          <i className="dot" style={plot.before} title="Close before the report" />
        ) : null}
        {plot.after ? (
          <i
            className={`dot ${move}`}
            style={plot.after}
            title={`Close the day after: ${pct(reaction.next_day_pct)}`}
          />
        ) : null}
      </div>
      <div className="reacted-ends">
        <span>{plot.daysBefore} days before</span>
        <span>{plot.daysAfter} days after</span>
      </div>
    </>
  );
}

function Customers({ largest, three, quote }: { largest: number; three: number; quote: string }) {
  const nextTwo = Math.max(three - largest, 0);
  const rest = Math.max(100 - three, 0);
  const words = `Largest customer ${share(largest)} of revenue, the next two ${share(nextTwo)}, everyone else ${share(rest)}`;
  return (
    <div title={quote}>
      <div className="customers" role="img" aria-label={words}>
        <i className="first" style={{ width: `${largest}%` }} />
        <i className="two" style={{ width: `${nextTwo}%` }} />
        <i className="rest" />
      </div>
      <div className="customers-legend">
        <span>
          <i className="first" />
          Largest {share(largest)}
        </span>
        <span>
          <i className="two" />
          Next two {share(nextTwo)}
        </span>
        <span>
          <i className="rest" />
          Everyone else {share(rest)}
        </span>
      </div>
    </div>
  );
}

// --- eight quarters ---

function Record({ data }: { data: ReportsData }) {
  if (data.quarters.length === 0) return null;
  return (
    <section className="card">
      <div className="card-head baseline">
        <h2>Do they keep their word?</h2>
        <div className="legend record-legend">
          <span>
            <i className="more">▲</i>
            Did more
          </span>
          <span>
            <i className="as_said">●</i>
            As said
          </span>
          <span>
            <i className="short">▼</i>
            Fell short
          </span>
          <span>
            <i />
            No guidance or no read
          </span>
        </div>
      </div>
      <div className="scroll-x">
        <div className="record">
          <div className="record-row">
            <span />
            {data.quarters.map((quarter) => (
              <span key={quarter} className="record-quarter">
                {quarter}
              </span>
            ))}
            <span className="record-score muted">Kept or beat</span>
          </div>
          {data.record.map((row) => (
            <div key={row.isin} className="record-row">
              <span className="record-name">{row.name}</span>
              {row.cells.map((cell, index) => {
                const quarter = data.quarters[index] ?? "";
                const judged = cell === "more" || cell === "as_said" || cell === "short";
                return (
                  <span
                    key={quarter}
                    className={`record-cell ${judged ? cell : ""}`}
                    title={`${row.name}, ${quarter}: ${cell ? VERDICTS[cell].long : "No read"}`}
                  >
                    {judged ? VERDICTS[cell].symbol : ""}
                  </span>
                );
              })}
              <span className={row.judged ? "record-score" : "record-score muted"}>
                {row.judged ? `${row.kept} of ${row.judged}` : "none"}
              </span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
