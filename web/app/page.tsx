import { redirect } from "next/navigation";
import { connection } from "next/server";
import { load } from "@/lib/server";

/** Opens the last chat, so a new visit continues where you stopped. */
export default async function Home() {
  await connection();
  const { id } = await load<{ id: string | null }>("/chats/latest");
  redirect(`/c/${id ?? crypto.randomUUID()}`);
}
