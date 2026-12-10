import { type FormEvent, useId, useState } from "react";
import { Link } from "react-router";
import type { Candidate, Range } from "../api/client";
import { useLookup, useMeta, useUnwatch, useWatch, useWatchlist } from "../api/hooks";
import { pct } from "../format";
import { HEADS } from "../ranges";
import { Sparkline } from "./Sparkline";

const KINDS = { company: "Company", fund: "Fund", bitcoin: "Bitcoin" } as const;
const tone = (value: number) => (value >= 0 ? "up" : "down");

/** What the owner follows without holding it, and the lookup that adds to it. */
export function Watchlist({ range }: { range: Range }) {
  const meta = useMeta();
  const list = useWatchlist(range);
  const remove = useUnwatch();
  const rows = list.data?.rows ?? [];
  const readOnly = meta.data?.demo !== false;

  return (
    <section className="card table-card" aria-busy={list.isPending}>
      <div className="card-head baseline">
        <h2>Watchlist</h2>
      </div>
      {list.isError && !list.data ? <p className="error">{list.error.message}</p> : null}
      {rows.length ? (
        <div className="scroll-x">
          <div className="table watch">
            <div className="head">
              <span>Name</span>
              <span>Kind</span>
              <span>{HEADS[list.data?.range ?? range]}</span>
              <span className="right">Change</span>
              <span />
            </div>
            {rows.map((row) => (
              <div key={row.isin} className="row">
                <span>
                  <Link className="strong" to={`/watchlist/${row.isin}`}>
                    {row.name}
                  </Link>{" "}
                  <span className="tag">
                    {row.ticker} · {row.exchange}
                  </span>
                </span>
                <span className="muted">{KINDS[row.kind]}</span>
                {row.change_pct === null ? (
                  <>
                    <span />
                    <span className="right muted">Not available</span>
                  </>
                ) : (
                  <>
                    <Sparkline values={row.spark} />
                    <span className={`right strong ${tone(row.change_pct)}`}>
                      {pct(row.change_pct)}
                    </span>
                  </>
                )}
                <span className="actions">
                  <button
                    type="button"
                    className="btn plain"
                    disabled={readOnly || remove.isPending}
                    onClick={() => remove.mutate(row.isin)}
                    aria-label={`Remove ${row.name}`}
                  >
                    Remove
                  </button>
                </span>
              </div>
            ))}
          </div>
        </div>
      ) : list.data ? (
        <div className="muted">Nothing on the watchlist</div>
      ) : null}
      {remove.isError ? <div className="error">{remove.error.message}</div> : null}
      <Add readOnly={readOnly} />
    </section>
  );
}

function Add({ readOnly }: { readOnly: boolean }) {
  const inputId = useId();
  const [words, setWords] = useState("");
  const lookup = useLookup();
  const add = useWatch();
  const typed = words.trim();
  const found = lookup.data;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    add.reset();
    lookup.mutate(typed);
  };
  const pick = (candidate: Candidate) => {
    if (!candidate.isin) return;
    add.mutate(
      { isin: candidate.isin, symbol: candidate.symbol },
      {
        onSuccess: () => {
          setWords("");
          lookup.reset();
        },
      },
    );
  };
  const failure = lookup.error ?? add.error;

  return (
    <div className="watch-add">
      <form className="key-form" onSubmit={submit} autoComplete="off">
        <div className="field value">
          <label htmlFor={inputId}>Add to the watchlist by ticker or name</label>
          <input
            id={inputId}
            type="text"
            maxLength={40}
            autoCapitalize="characters"
            spellCheck={false}
            placeholder="For example SAP"
            value={words}
            disabled={readOnly}
            onChange={(event) => setWords(event.target.value)}
          />
        </div>
        <button
          type="submit"
          className="btn primary"
          disabled={readOnly || !typed || lookup.isPending}
        >
          Look up
        </button>
      </form>
      {found?.listings.length ? (
        <ul className="watch-found" aria-label={`Listings found for ${found.words}`}>
          {found.listings.map((candidate) => (
            <li key={candidate.symbol}>
              <span>
                <span className={candidate.why_not ? "strong muted" : "strong"}>
                  {candidate.ticker}
                </span>{" "}
                <span className="name">{candidate.name}</span>{" "}
                <span className="small muted">
                  · {candidate.exchange}
                  {candidate.currency ? ` · ${candidate.currency}` : ""}
                </span>
              </span>
              {candidate.why_not ? (
                <span className="small muted why">{candidate.why_not}</span>
              ) : (
                <button
                  type="button"
                  className="btn"
                  disabled={add.isPending}
                  onClick={() => pick(candidate)}
                  aria-label={`Add ${candidate.ticker} on ${candidate.exchange}`}
                >
                  Add
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      <output className={failure ? "form-note error" : "form-note"}>
        {failure
          ? failure.message
          : found && !found.listings.length
            ? `Nothing found for ${found.words}`
            : ""}
      </output>
    </div>
  );
}
