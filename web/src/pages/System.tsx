// The System page: the sources of the build plan and the runs. Everything on it comes
// from the `runs` table (through `/api/system`), nothing else.
import { useState } from "react";
import type { CostDay, Run, Source, System as SystemData } from "../api/client";
import { useMeta, useStartClaudeTest, useSystem } from "../api/hooks";
import { calendarDay, clock, dayAndClock, dayMonth, isoDay, monthYear, took, usd } from "../format";

const STATUS_WORD: Record<Run["status"], string> = {
  queued: "Queued",
  running: "Running",
  ok: "Fine",
  warning: "Fine, with a warning",
  failed: "Failed",
};

/** How many runs the list shows before "Show all". */
const RUNS_SHOWN = 12;

function Pills({ sources }: { sources: readonly Source[] }) {
  const ran = sources.filter((s) => s.status !== "none");
  const fine = sources.filter((s) => s.status === "ok").length;
  const troubled = sources.filter((s) => s.status === "warning" || s.status === "failed");
  return (
    <div className="pills">
      <span className="pill">
        <span className={`dot ${ran.length && fine === ran.length ? "ok" : ""}`} />
        {ran.length ? `${fine} of ${sources.length} sources fine` : "No source has run yet"}
      </span>
      {ran.length && ran.length < sources.length ? (
        <span className="pill">
          <span className="dot" />
          {sources.length - ran.length} without a run yet
        </span>
      ) : null}
      {troubled.map((s) => (
        <span key={s.id} className={`pill ${s.status}`}>
          <span className={`dot ${s.status}`} />
          {s.name}: {s.status_text}
        </span>
      ))}
    </div>
  );
}

function RunRow({ run, now, timeZone }: { run: Run; now: Date; timeZone: string }) {
  const text = run.result ?? STATUS_WORD[run.status];
  return (
    <div className="row">
      <span className="muted">{dayAndClock(new Date(run.at), now, timeZone)}</span>
      <span className="job">
        {run.label}
        {run.repeats > 0 ? <span className="muted"> ×{run.repeats + 1}</span> : null}
      </span>
      <span className="right">{run.duration_ms === null ? "" : took(run.duration_ms)}</span>
      <span className="with-dot">
        <span className={`dot ${run.status}`} title={STATUS_WORD[run.status]} />
        {text}
      </span>
      <span className="right">{run.cost_usd === null ? "" : usd(run.cost_usd)}</span>
    </div>
  );
}

function Runs({ system, timeZone }: { system: SystemData; timeZone: string }) {
  const start = useStartClaudeTest();
  const [showAll, setShowAll] = useState(false);
  const shown = showAll ? system.runs : system.runs.slice(0, RUNS_SHOWN);
  const now = new Date(system.as_of);
  const busy = system.claude_test_running || start.isPending;
  return (
    <section className="card table-card">
      <div className="card-head">
        <h2>Runs</h2>
        <button
          type="button"
          className="btn"
          disabled={!system.claude_test_available || busy}
          onClick={() => start.mutate()}
        >
          {busy ? "Testing the Claude connection" : "Test Claude connection"}
        </button>
      </div>
      {start.isError ? <p className="error">{start.error.message}</p> : null}
      <div className="scroll-x">
        <div className="table runs">
          <div className="head">
            <span>Started</span>
            <span>Job</span>
            <span className="right">Took</span>
            <span>Result</span>
            <span className="right">Cost</span>
          </div>
          {system.runs.length === 0 ? <div className="empty-row">No runs yet</div> : null}
          {shown.map((run) => (
            <RunRow key={run.id} run={run} now={now} timeZone={timeZone} />
          ))}
        </div>
      </div>
      {system.runs.length > RUNS_SHOWN ? (
        <div>
          <button type="button" className="btn plain" onClick={() => setShowAll(!showAll)}>
            {showAll ? "Show fewer" : `Show all ${system.runs.length}`}
          </button>
        </div>
      ) : null}
    </section>
  );
}

function lastAnswer(source: Source, now: Date, timeZone: string): string {
  if (!source.last_answer_at) return "Not available";
  const at = new Date(source.last_answer_at);
  if (isoDay(at, timeZone) === isoDay(now, timeZone)) return clock(at, timeZone);
  return `${dayMonth(at, timeZone)} ${clock(at, timeZone)}`;
}

function stripLabel(source: Source): string {
  const count = (status: string) => source.days.filter((d) => d.status === status).length;
  return `Last 14 days: ${count("ok")} fine, ${count("warning")} slow or retried, ${count("failed")} failed, ${count("none")} without a run`;
}

function Sources({ system, timeZone }: { system: SystemData; timeZone: string }) {
  const now = new Date(system.as_of);
  return (
    <section className="card table-card">
      <div className="card-head">
        <h2>Sources</h2>
        <div className="legend">
          <span>
            <i className="day-ok" />
            Fine
          </span>
          <span>
            <i className="day-warning" />
            Slow or retried
          </span>
          <span>
            <i className="day-failed" />
            Failed
          </span>
        </div>
      </div>
      <div className="scroll-x">
        <div className="table sources">
          <div className="head">
            <span>Source</span>
            <span>Status</span>
            <span>Last answer</span>
            <span className="right">Answer time</span>
            <span>Used today</span>
            <span>Last 14 days</span>
          </div>
          {system.sources.map((source) => (
            <div className="row" key={source.id}>
              <span>
                <span className="name">{source.name}</span>
                <span className="use">{source.use}</span>
              </span>
              <span className="with-dot">
                <span className={`dot ${source.status}`} />
                {source.status_text}
              </span>
              <span className="muted">{lastAnswer(source, now, timeZone)}</span>
              <span className="right">{source.took_ms === null ? "" : took(source.took_ms)}</span>
              <span>{source.used_today}</span>
              <span className="strip" role="img" aria-label={stripLabel(source)}>
                {source.days.map((day) => (
                  <i key={day.date} className={`day-${day.status}`} />
                ))}
              </span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

// --- what it costs ---

const JOB_COLOURS = ["#257de0", "#84b9f3", "#c9a24a", "#a78bda", "#8f8b80"];

/** A round figure at or above the dearest day, for the top of the plot. */
function ceiling(value: number): number {
  for (const step of [0.1, 0.2, 0.5, 1, 1.5, 2, 3, 5, 10, 20, 50, 100, 200]) {
    if (value <= step) return step;
  }
  return Math.ceil(value / 100) * 100;
}

function Costs({ system, timeZone }: { system: SystemData; timeZone: string }) {
  const days: readonly CostDay[] = system.claude_cost_days;
  const total = days.reduce((sum, day) => sum + day.usd, 0);
  // the jobs in the order of what they cost over these days, dearest first
  const byJob = new Map<string, { label: string; usd: number }>();
  for (const day of days) {
    for (const part of day.parts) {
      const have = byJob.get(part.job) ?? { label: part.label, usd: 0 };
      byJob.set(part.job, { label: part.label, usd: have.usd + part.usd });
    }
  }
  const jobs = [...byJob.entries()].sort((a, b) => b[1].usd - a[1].usd);
  const colour = (job: string) =>
    JOB_COLOURS[
      Math.min(
        jobs.findIndex(([name]) => name === job),
        JOB_COLOURS.length - 1,
      )
    ];
  const top = ceiling(Math.max(...days.map((day) => day.usd), 0.01));
  const first = days[0];
  const last = days[days.length - 1];
  const budget = system.claude_budget_usd;
  const month = system.claude_cost_month_usd;
  const now = new Date(system.as_of);
  return (
    <section className="card">
      <div className="card-head baseline">
        <div>
          <h2>What it costs</h2>
          <div className="cost-line">
            <span>
              <span className="cost-total">{usd(total)}</span>{" "}
              <span className="muted">in the last {days.length} days</span>
            </span>
            <span className="small muted">
              {usd(month)} so far in {monthYear(now, timeZone)} · budget {usd(budget)} a month ·
              jobs stop at {usd(system.claude_cap_usd)}
            </span>
          </div>
        </div>
      </div>
      <div
        className="cost-meter"
        role="img"
        aria-label={`${usd(month)} of ${usd(budget)} spent this month; the jobs stop at ${usd(system.claude_cap_usd)}`}
      >
        <i className="spent" style={{ width: `${Math.min((month / budget) * 100, 100)}%` }} />
        <i
          className="cap"
          style={{ left: `${Math.min((system.claude_cap_usd / budget) * 100, 100)}%` }}
        />
      </div>
      {jobs.length ? (
        <div className="cost-legend">
          {jobs.map(([job, sum]) => (
            <span key={job}>
              <i style={{ background: colour(job) }} />
              {sum.label} <b>{usd(sum.usd)}</b>
            </span>
          ))}
        </div>
      ) : null}
      <div className="cost-plot">
        <div className="cost-area">
          {[1, 0.5, 0].map((share) => (
            <div key={share} className="cost-tick" style={{ top: `${(1 - share) * 100}%` }}>
              <span>{usd(top * share)}</span>
            </div>
          ))}
          <div
            className="cost-bars"
            role="img"
            aria-label={`Claude cost per day for the last ${days.length} days, stacked by job`}
          >
            {days.map((day) => (
              <div
                key={day.day}
                title={`${calendarDay(day.day)}: ${usd(day.usd)}${day.parts.map((part) => `, ${part.label} ${usd(part.usd)}`).join("")}`}
              >
                {day.parts.map((part) => (
                  <i
                    key={part.job}
                    style={{ height: `${(part.usd / top) * 100}%`, background: colour(part.job) }}
                  />
                ))}
              </div>
            ))}
          </div>
        </div>
        <div className="cost-ends">
          <span>{first ? calendarDay(first.day) : ""}</span>
          <span>{last ? calendarDay(last.day) : ""}</span>
        </div>
      </div>
    </section>
  );
}

function Tiles({ system, timeZone }: { system: SystemData; timeZone: string }) {
  const now = new Date(system.as_of);
  const latest = system.runs[0];
  return (
    <div className="tiles">
      <div className="tile">
        <div className="label">Last run</div>
        <div className="value">
          {latest ? dayAndClock(new Date(latest.at), now, timeZone) : "Not available"}
        </div>
        <div className="sub">{latest ? latest.label : "\u00a0"}</div>
      </div>
      <div className="tile">
        <div className="label">Claude cost, {monthYear(now, timeZone)}</div>
        <div className="value">{usd(system.claude_cost_month_usd)}</div>
        <div className="sub">of {usd(system.claude_budget_usd)} budget, in US dollars</div>
      </div>
    </div>
  );
}

export function System() {
  const meta = useMeta();
  const system = useSystem();
  const timeZone = meta.data?.timezone ?? "Europe/Berlin";
  const data = system.data;
  return (
    <>
      <div className="page-head">
        <h1>System</h1>
        {data ? <Pills sources={data.sources} /> : null}
      </div>
      {system.isError && !data ? <p className="error">{system.error.message}</p> : null}
      {data ? (
        <>
          <Tiles system={data} timeZone={timeZone} />
          <Runs system={data} timeZone={timeZone} />
          <Sources system={data} timeZone={timeZone} />
          <Costs system={data} timeZone={timeZone} />
        </>
      ) : null}
    </>
  );
}
