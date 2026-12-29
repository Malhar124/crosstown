import Link from "next/link";
import type { ReactNode } from "react";
import { ChatLink } from "./ChatLink";
import { Icon } from "./Icon";

const PAGES = [
  ["History", "/history"],
  ["Activity", "/requests"],
  ["Profile", "/profile"],
] as const;
const ACTIVITY = [
  ["Requests", "/requests"],
  ["Costs", "/costs"],
  ["Tests", "/tests"],
] as const;

type Page = "Chat" | "History" | "Profile" | "Privacy" | (typeof ACTIVITY)[number][0];

export function Header({ page, children }: { page: Page; children?: ReactNode }) {
  const activity = ACTIVITY.some(([name]) => name === page);
  return (
    <>
      <header className="header">
        <ChatLink current={page === "Chat"} className="logo">
          Crosstown
        </ChatLink>
        <nav aria-label="Pages">
          <ChatLink current={page === "Chat"}>Chat</ChatLink>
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
          <Icon name="plus" />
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
