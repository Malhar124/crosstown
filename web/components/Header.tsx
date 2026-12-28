import Link from "next/link";
import type { ReactNode } from "react";
import { ChatLink } from "./ChatLink";

const PAGES = [
  ["History", "/history"],
  ["Activity", "/requests"],
] as const;
const ACTIVITY = [
  ["Requests", "/requests"],
  ["Costs", "/costs"],
  ["Tests", "/tests"],
] as const;

type Page = "Chat" | "History" | (typeof ACTIVITY)[number][0];

export function Header({ page, children }: { page: Page; children?: ReactNode }) {
  const activity = ACTIVITY.some(([name]) => name === page);
  return (
    <>
      <header className="header">
        <strong className="logo">Crosstown</strong>
        <nav aria-label="Pages">
          <ChatLink current={page === "Chat"} />
          {PAGES.map(([name, href]) => {
            const current = name === page ? "page" : name === "Activity" && activity ? "true" : undefined;
            return (
              <Link key={name} href={href} prefetch={false} aria-current={current}>
                {name}
              </Link>
            );
          })}
        </nav>
        {children}
        <Link href="/new" prefetch={false} className="outline">
          New chat
        </Link>
      </header>
      {activity && (
        <nav className="tabs" aria-label="Activity">
          {ACTIVITY.map(([name, href]) => (
            <Link key={name} href={href} prefetch={false} aria-current={name === page ? "page" : undefined}>
              {name}
            </Link>
          ))}
        </nav>
      )}
    </>
  );
}
