"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useSyncExternalStore } from "react";
import { chatPath } from "@/lib/chat";

const never = () => () => {};

export function ChatLink({ current }: { current: boolean }) {
  const here = usePathname();
  const open = useSyncExternalStore(never, chatPath, () => "/");
  return (
    <Link href={current ? here : open} prefetch={false} aria-current={current ? "page" : undefined}>
      Chat
    </Link>
  );
}
