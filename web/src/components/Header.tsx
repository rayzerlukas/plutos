import { NavLink } from "react-router";
import { useMeta } from "../api/hooks";

const PAGES = [
  { to: "/", label: "Overview" },
  { to: "/positions", label: "Positions" },
  { to: "/reports", label: "Reports" },
  { to: "/market", label: "Market" },
  { to: "/system", label: "System" },
  { to: "/settings", label: "Settings" },
] as const;

export function Header() {
  const meta = useMeta();
  return (
    <header className="site-header">
      <div className="left">
        <span className="logo">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v10M9 9.5h4.5a2 2 0 0 1 0 4H9" />
          </svg>
          plutos
        </span>
        <nav aria-label="Pages" className="site-nav">
          {PAGES.map((page) => (
            <NavLink key={page.to} to={page.to} end={page.to === "/"}>
              {page.label}
            </NavLink>
          ))}
        </nav>
      </div>
      {meta.data?.demo ? <span className="header-note">Sample data</span> : null}
    </header>
  );
}
