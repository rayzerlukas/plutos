// The news blocks of the Overview, Market and position pages: what the news job decided
// about each item. One sentence on what happened, one on why it matters, the positions
// it is about and the place it stands.
import { Link } from "react-router";
import type { News } from "../api/client";
import { dayMonth } from "../format";

export function NewsList({ news, timeZone }: { news: News; timeZone: string }) {
  if (!news.available) return <div className="empty-row">Not available</div>;
  if (news.items.length === 0) return <div className="empty-row">Nothing in the last 14 days</div>;
  return (
    <ul className="news">
      {news.items.map((item) => (
        <li key={item.id}>
          <div className="news-when">
            <span className="news-tag">
              <i className={item.big_picture ? "big" : ""} />
              {item.tag}
            </span>
            <span className="small muted">{dayMonth(new Date(item.published_at), timeZone)}</span>
          </div>
          <div className="news-text">
            <div className="news-what">{item.what}</div>
            <div className="news-why">{item.why}</div>
            <div className="news-from">
              {item.positions.map((position) => (
                <Link key={position.isin} to={`/positions/${position.isin}`}>
                  {position.name}
                </Link>
              ))}
              <a href={item.link} target="_blank" rel="noreferrer" title={item.title}>
                {item.source || "Source"}
              </a>
            </div>
          </div>
        </li>
      ))}
    </ul>
  );
}
