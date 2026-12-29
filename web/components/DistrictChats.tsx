"use client";

import { useEffect, useRef, useState } from "react";
import { type ChatList, get } from "@/lib/gateway";
import { type District, DISTRICTS } from "@/lib/skyline";
import { ChatItem } from "./History";

const date = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });

type Props = { district: District; /** The open chat. */ chat: string; onClose: () => void };

/** All chats of one district, over the sky of the city. The city below stays in use. */
export function DistrictChats({ district, chat, onClose }: Props) {
  const box = useRef<HTMLElement>(null);
  const [list, setList] = useState<ChatList>();
  const [message, setMessage] = useState("Loading the chats.");

  // The city has only the newest requests, so the gateway gives the complete list.
  useEffect(() => {
    let old = false;
    get<ChatList>(`/chats?district=${district}&limit=1000`).then(
      (found) => {
        if (old) return;
        setList(found);
        setMessage(found.chats.length ? "" : "There are no chats here now.");
      },
      () => !old && setMessage("The gateway does not answer. Close this list, then try again."),
    );
    return () => {
      old = true;
    };
  }, [district]);

  // The keyboard goes into the list, and back to the same control after it.
  useEffect(() => {
    const before = document.activeElement;
    box.current?.focus({ preventScroll: true });
    return () => {
      if (document.activeElement === document.body && before instanceof HTMLElement) before.focus({ preventScroll: true });
    };
  }, []);

  return (
    <section
      ref={box}
      className="district"
      tabIndex={-1}
      aria-label={`Chats in ${DISTRICTS[district].name}`}
      onKeyDown={(event) => event.key === "Escape" && onClose()}
    >
      <div>
        <h2>
          {DISTRICTS[district].name}
          {list && (
            <span>
              {" "}
              {list.chats.length} {list.chats.length === 1 ? "chat" : "chats"}
            </span>
          )}
        </h2>
        <button type="button" className="action" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="note" role="status">
        {message}
      </p>
      {list && (
        <ul className="chats">
          {list.chats.map((each) => (
            <li key={each.id}>
              <ChatItem chat={each} detail={date.format(each.updated_at * 1000)} open={each.id === chat} onClick={onClose} />
            </li>
          ))}
        </ul>
      )}
      {list?.more && <p className="note">Search in History to find an older chat.</p>}
    </section>
  );
}
