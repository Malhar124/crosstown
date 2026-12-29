import { connection } from "next/server";
import { get, type Status } from "@/lib/gateway";
import { visitorAddress } from "@/lib/server";

/** For the host. It asks with its own address, which the gateway refuses, so this does not go through `/api`. */
export async function GET() {
  await connection();
  try {
    await get<Status>("/status", await visitorAddress());
    return new Response("ok");
  } catch {
    return new Response("The gateway does not answer.", { status: 503 });
  }
}
