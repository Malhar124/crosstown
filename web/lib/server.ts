import { headers } from "next/headers";
import { get } from "./gateway";

/** The gateway counts the requests of each visitor address. The host writes it. */
export async function visitorAddress(): Promise<Record<string, string>> {
  const address = (await headers()).get("x-real-ip");
  return address ? { "x-real-ip": address } : {};
}

/** For server pages: the gateway finds the visitor from the cookie, and refuses an address that is not ours. */
export async function load<T>(path: string): Promise<T> {
  const sent = await headers();
  return get<T>(path, {
    cookie: sent.get("cookie") ?? "",
    "x-forwarded-host": sent.get("host") ?? "",
    ...(await visitorAddress()),
  });
}
