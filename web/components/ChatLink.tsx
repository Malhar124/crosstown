"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useSyncExternalStore } from "react";
import { chatPath } from "@/lib/chat";

const never = () => () => {};

/** Goes to the chat that was open last. The name of the app and the word "Chat" go to the same place. */
export function ChatLink({ current, className, children }: { current: boolean; className?: string; children: ReactNode }) {
  const here = usePathname();
  const open = useSyncExternalStore(never, chatPath, () => "/");
  return (
    <Link href={current ? here : open} prefetch={false} className={className} aria-current={current ? "page" : undefined}>
      {children}
    </Link>
  );
}
