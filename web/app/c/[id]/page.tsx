import type { Metadata } from "next";
import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import { Chat } from "@/components/Chat";
import { type ChatMessage, type RequestRow, type Status } from "@/lib/gateway";
import { load } from "@/lib/server";

export const metadata: Metadata = {
  title: "Chat",
  description: "Ask a question. The router selects a small, medium, or large model.",
};

export default async function ChatPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[\w-]{1,64}$/.test(id)) notFound();
  const [messages, { requests }, status] = await Promise.all([
    load<ChatMessage[]>(`/chats/${id}`),
    load<{ requests: RequestRow[] }>("/requests?limit=60"),
    load<Status>("/status"),
  ]);
  const width = (await cookies()).get("panel")?.value ?? "";
  const panel = /^\d{3,4}$/.test(width) ? `${width}px` : undefined;
  return <Chat key={id} id={id} saved={messages} requests={requests} status={status} panel={panel} />;
}
