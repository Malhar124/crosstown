/** The open chat of this browser tab. The gateway does not know a chat before its first question. */
export const keepChat = (id: string) => sessionStorage.setItem("chat", id);
/** After a deletion or a log out, "Chat" must open a new chat. */
export const forgetChat = () => sessionStorage.removeItem("chat");

export function chatPath(): string {
  const id = sessionStorage.getItem("chat");
  return id ? `/c/${id}` : "/";
}

/** The chats in groups, one for each day in the time zone of the reader. The order stays the same. */
export function byDay<Chat extends { updated_at: number }>(chats: Chat[], now: number, timeZone: string): [string, Chat[]][] {
  const { format } = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone });
  // A day can have 23 or 25 hours, so go back one hour at a time.
  let yesterday = now;
  while (format(yesterday) === format(now)) yesterday -= 3600 * 1000;
  const names = new Map([[format(now), "Today"], [format(yesterday), "Yesterday"]]);
  const days = new Map<string, Chat[]>();
  for (const chat of chats) {
    const date = format(chat.updated_at * 1000);
    const day = names.get(date) ?? date;
    days.set(day, [...(days.get(day) ?? []), chat]);
  }
  return [...days];
}
