import type { Metadata } from "next";
import { connection } from "next/server";
import { Header } from "@/components/Header";
import { History } from "@/components/History";
import { type ChatList, get } from "@/lib/gateway";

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
        <History saved={await get<ChatList>("/chats")} />
      </main>
    </>
  );
}
