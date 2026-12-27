import Link from "next/link";
import type { ReactNode } from "react";

const PAGES = [
  ["Chat", "/"],
  ["Requests", "/requests"],
  ["Tests", "/tests"],
  ["Costs", "/costs"],
] as const;

export function Header({ page, children }: { page: (typeof PAGES)[number][0]; children?: ReactNode }) {
  return (
    <header className="header">
      <strong className="logo">Crosstown</strong>
      <nav aria-label="Pages">
        {PAGES.map(([name, href]) => (
          <Link key={name} href={href} prefetch={false} aria-current={name === page ? "page" : undefined}>
            {name}
          </Link>
        ))}
      </nav>
      {children}
    </header>
  );
}
