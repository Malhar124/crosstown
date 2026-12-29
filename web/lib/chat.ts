/** The open chat of this browser tab. The gateway does not know a chat before its first question. */
export const keepChat = (id: string) => sessionStorage.setItem("chat", id);
/** After a deletion or a log out, "Chat" must open a new chat. */
export const forgetChat = () => sessionStorage.removeItem("chat");

export function chatPath(): string {
  const id = sessionStorage.getItem("chat");
  return id ? `/c/${id}` : "/";
}
