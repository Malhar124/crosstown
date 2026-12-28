import type { Metadata } from "next";
import { connection } from "next/server";
import { Header } from "@/components/Header";
import { History } from "@/components/History";
import { type ChatList } from "@/lib/gateway";
import { load } from "@/lib/server";

export const metadata: Metadata = {
  title: "History",
  description: "Search, open, and delete your chats.",
};

export default async function HistoryPage() {
  await connection();
  return (
    <>
      <Header page="History" />
      <main className="page">
        <h1>Your chats</h1>
        <p className="note">A new chat shows here after its first question.</p>
        <History saved={await load<ChatList>("/chats")} />
      </main>
    </>
  );
}
