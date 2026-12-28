"use client";

import Link from "next/link";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <main className="page" role="alert">
      <h1>The gateway does not answer.</h1>
      <p className="note">
        Start it with <code>make dev</code>, then try again.
      </p>
      <div className="actions">
        <button type="button" className="outline" onClick={reset}>
          Try again
        </button>
        <Link href="/" className="outline">
          Go to the chat
        </Link>
      </div>
    </main>
  );
}
