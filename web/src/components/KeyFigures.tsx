// The "Key figures" card of a company: the same blocks for a position and for
// something watched, which has no row about the owner's own dividends.
import type { FigureBlock } from "../api/client";
import { useFigures } from "../api/hooks";
import { calendarDay } from "../format";
import { FigureLine } from "./FigureLine";

function Block({
  block,
  currency,
  quarters,
}: {
  block: FigureBlock;
  currency: string | null;
  quarters: number;
}) {
  return (
    <section className="figure-block" aria-label={block.title}>
      <div className="figure-row figure-head">
        <h3>{block.title}</h3>
        <span>Latest</span>
        <span>{block.column}</span>
        <span>{quarters === 1 ? "1 quarter" : `${quarters} quarters`}</span>
      </div>
      {block.rows.map((row) => (
        <FigureLine key={row.id} row={row} currency={currency} />
      ))}
    </section>
  );
}

export function KeyFigures({ isin, watched = false }: { isin: string; watched?: boolean }) {
  const figures = useFigures(isin, watched);
  const data = figures.data;
  return (
    <section className="card" aria-busy={figures.isPending}>
      <div className="card-head baseline">
        <h2>Key figures</h2>
        {data?.available && data.quarter_end ? (
          <span className="small muted">
            Quarter to {calendarDay(data.quarter_end)}
            {data.filed ? ` · reported ${calendarDay(data.filed)}` : ""}
          </span>
        ) : null}
      </div>
      {data?.available ? (
        <div className="figure-blocks">
          {data.blocks.map((block) => (
            <Block key={block.id} block={block} currency={data.currency} quarters={data.quarters} />
          ))}
        </div>
      ) : figures.isPending ? null : (
        <div className="empty-row">Not available</div>
      )}
    </section>
  );
}
