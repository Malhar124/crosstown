"use client";

import { useEffect, useState } from "react";
import { Icon } from "./Icon";

const LABEL = { ready: "Copy", done: "Copied", failed: "Not copied" };

/** `text` is a function, because the text can still change during an answer. */
export function CopyButton({ text, name }: { text: () => string; name: string }) {
  const [state, setState] = useState<keyof typeof LABEL>("ready");
  useEffect(() => {
    if (state === "ready") return;
    const timer = setTimeout(() => setState("ready"), 2000);
    return () => clearTimeout(timer);
  }, [state]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text());
      setState("done");
    } catch {
      setState("failed");
    }
  };
  return (
    <button type="button" className="action" onClick={() => void copy()}>
      <Icon name={state === "done" ? "done" : "copy"} />
      <span aria-live="polite">{LABEL[state]}</span>
      <span className="sr"> {name}</span>
    </button>
  );
}
