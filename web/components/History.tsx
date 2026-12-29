"use client";

import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { byDay } from "@/lib/chat";
import { type ChatList, GATEWAY, get } from "@/lib/gateway";
import { DISTRICTS, isDistrict } from "@/lib/skyline";
import { Icon } from "./Icon";

type Chat = ChatList["chats"][number];
const never = () => () => {};
const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

/** The title of a chat with one detail, for example its date. It opens the chat. */
export function ChatItem({ chat, detail, open, onClick }: { chat: Chat; detail: string; open?: boolean; onClick?: () => void }) {
  return (
    <Link href={`/c/${chat.id}`} prefetch={false} onClick={onClick} aria-current={open ? "page" : undefined}>
      <strong>{chat.title}</strong>
      <span>
        {detail}, {chat.questions} {chat.questions === 1 ? "question" : "questions"}
        {open && ", open now"}
      </span>
    </Link>
  );
}

type Props = { saved: ChatList; /** The time and the zone of the server, for the first view only. */ loaded: number; zone: string };

export function History({ saved, loaded, zone }: Props) {
  const [list, setList] = useState(saved);
  const [now, setNow] = useState(loaded);
  const timeZone = useSyncExternalStore(never, browserZone, () => zone);
  const [search, setSearch] = useState("");
  const [deleting, setDeleting] = useState<string>();
  const [message, setMessage] = useState("");
  const input = useRef<HTMLInputElement>(null);

  // The browser can show an old copy of this page after Back, so load the list on the first view too.
  useEffect(() => {
    let old = false;
    const timer = setTimeout(async () => {
      try {
        const found = await get<ChatList>(`/chats?q=${encodeURIComponent(search)}`);
        if (old) return;
        setList(found);
        setNow(Date.now());
        setMessage("");
      } catch {
        if (!old) setMessage("The gateway does not answer. Start it, then search again.");
      }
    }, search ? 200 : 0);
    return () => {
      old = true;
      clearTimeout(timer);
    };
  }, [search]);

  const remove = async (id: string) => {
    const response = await fetch(`${GATEWAY}/chats/${id}`, { method: "DELETE" }).catch(() => undefined);
    setDeleting(undefined);
    input.current?.focus();
    if (!response?.ok) return setMessage("The chat was not deleted. Make sure that the gateway runs, then try again.");
    setList(({ chats, more }) => ({ chats: chats.filter((chat) => chat.id !== id), more }));
    setMessage("The chat was deleted.");
  };

  return (
    <>
      <label className="search">
        Search questions and answers
        <input ref={input} type="search" maxLength={200} value={search} onChange={(e) => setSearch(e.target.value)} />
        <Icon name="search" />
      </label>
      <p className="note" role="status">
        {message}
      </p>
      {list.chats.length === 0 && (
        <p className="note">
          {search.trim() ? (
            "No chat has this text."
          ) : (
            <>
              There are no chats. <Link href="/new">Ask the first question.</Link>
            </>
          )}
        </p>
      )}
      {byDay(list.chats, now, timeZone).map(([day, chats]) => (
        <section key={day}>
          <h2 className="day">{day}</h2>
          <ul className="chats">
            {chats.map((chat) => (
              <li key={chat.id}>
                <ChatItem chat={chat} detail={DISTRICTS[isDistrict(chat.district) ? chat.district : "town"].name} />
                {deleting === chat.id ? (
                  <div className="actions" role="group" aria-label={`Delete "${chat.title}"? You cannot undo this.`}>
                    <button type="button" className="action danger" onClick={() => void remove(chat.id)}>
                      <Icon name="delete" />
                      Delete forever
                    </button>
                    <button type="button" className="action" autoFocus onClick={() => setDeleting(undefined)}>
                      Keep
                    </button>
                  </div>
                ) : (
                  <button type="button" className="action quiet" aria-label={`Delete "${chat.title}"`} onClick={() => setDeleting(chat.id)}>
                    <Icon name="delete" />
                    Delete
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
      {list.more && <p className="note">This list has the newest {list.chats.length} chats. Search to find an older one.</p>}
    </>
  );
}
