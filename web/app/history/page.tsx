import type { Metadata } from "next";
import { connection } from "next/server";
import { Header } from "@/components/Header";
import { History } from "@/components/History";
import { ChatLife } from "@/components/SignIn";
import { type ChatList, type Status } from "@/lib/gateway";
import { load } from "@/lib/server";

export const metadata: Metadata = {
  title: "History",
  description: "Search, open, and delete your chats.",
};

export default async function HistoryPage() {
  await connection();
  const [chats, status] = await Promise.all([load<ChatList>("/chats"), load<Status>("/status")]);
  return (
    <>
      <Header page="History" />
      <main className="page">
        <h1>Your chats</h1>
        <p className="note">
          A new chat shows here after its first question. <ChatLife status={status} />
        </p>
        <History saved={chats} loaded={Date.now()} zone={Intl.DateTimeFormat().resolvedOptions().timeZone} />
      </main>
    </>
  );
}
