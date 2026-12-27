import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Chat } from "@/components/Chat";
import { type ChatMessage, get, type RequestRow, type Status } from "@/lib/gateway";

export const metadata: Metadata = {
  title: "Chat",
  description: "Ask a question. The router selects the local model or the cloud model.",
};

export default async function ChatPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[\w-]{1,64}$/.test(id)) notFound();
  const [messages, { requests }, status] = await Promise.all([
    get<ChatMessage[]>(`/chats/${id}`),
    get<{ requests: RequestRow[] }>("/requests?limit=60"),
    get<Status>("/status"),
  ]);
  return <Chat key={id} id={id} saved={messages} requests={requests} status={status} />;
}
