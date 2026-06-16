"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactElement, ReactNode } from "react";

const NAV_ITEMS = [
  { href: "/", label: "Overview" },
  { href: "/matches", label: "Matches" },
  { href: "/teams", label: "Teams" },
  { href: "/tournaments", label: "Tournaments" },
  { href: "/players", label: "Players" },
  { href: "/model", label: "Model" },
  { href: "/jobs", label: "Jobs" },
  { href: "/data-health", label: "Data Health" }
];

function isActive(pathname: string, href: string): boolean {
  if (href === "/") {
    return pathname === "/";
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function AppShell({ children }: { children: ReactNode }): ReactElement {
  const pathname = usePathname();

  return (
    <div className="app-shell">
      <aside className="app-sidebar" aria-label="Primary navigation">
        <Link className="app-brand" href="/">
          <span>WC26</span>
          <strong>Prediction Cockpit</strong>
        </Link>
        <nav className="app-nav-list">
          {NAV_ITEMS.map((item) => {
            const active = isActive(pathname, item.href);
            return (
              <Link
                aria-current={active ? "page" : undefined}
                className={active ? "nav-item nav-item-active" : "nav-item"}
                href={item.href}
                key={item.href}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </aside>
      <div className="app-main-frame">
        <header className="app-topbar">
          <form action="/matches" className="global-search">
            <label htmlFor="global-search">Search</label>
            <input id="global-search" name="team" placeholder="Team or matchup" type="search" />
          </form>
          <div className="topbar-status">
            <span>WC26 only</span>
          </div>
        </header>
        <div className="app-content">{children}</div>
      </div>
    </div>
  );
}
