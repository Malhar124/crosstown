import type { Metadata } from "next";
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
  return <Chat key={id} id={id} saved={messages} requests={requests} status={status} />;
}
