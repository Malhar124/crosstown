import { redirect } from "next/navigation";
import { connection } from "next/server";

/** Each visit opens an empty chat. The gateway saves it with the first question. */
export default async function NewChat() {
  await connection();
  redirect(`/c/${crypto.randomUUID()}`);
}
