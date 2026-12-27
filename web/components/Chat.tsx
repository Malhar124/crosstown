"use client";

import { useChat } from "@ai-sdk/react";
import { DefaultChatTransport } from "ai";
import { useRouter } from "next/navigation";
import { type FormEvent, type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { sections } from "@/lib/answer";
import { type ChatMessage, dollars, GATEWAY, get, type Mode, type RequestRow, seconds, type Status } from "@/lib/gateway";
import { Answer } from "./Answer";
import { Header } from "./Header";
import { Skyline } from "./Skyline";

const MODES: [Mode, string][] = [
  ["auto", "Auto"],
  ["local", "Local"],
  ["api", "Cloud"],
];

// The gateway has the chat history, so send only the question. A retry sends the same message ID.
const transport = new DefaultChatTransport<ChatMessage>({
  api: `${GATEWAY}/chat`,
  prepareSendMessagesRequest: ({ id, messages, body }) => {
    const question = messages.findLast((message) => message.role === "user");
    return { body: { id, mode: body?.mode, message: question } };
  },
});

type Props = { id: string; saved: ChatMessage[]; requests: RequestRow[]; status: Status };

export function Chat({ id, saved, requests: savedRequests, status: savedStatus }: Props) {
  const router = useRouter();
  const [requests, setRequests] = useState(savedRequests);
  const [status, setStatus] = useState(savedStatus);
  const [mode, setMode] = useState<Mode>();
  const [loaded, setLoaded] = useState(false);
  const [failedNow, setFailedNow] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);

  const refresh = useCallback(async () => {
    try {
      const [ledger, now] = await Promise.all([
        get<{ requests: RequestRow[] }>("/requests?limit=60"),
        get<Status>("/status"),
      ]);
      setRequests(ledger.requests);
      setStatus(now);
      setFailedNow(false);
    } catch {
      // The gateway is off. The next question shows the error with a Retry button.
    }
  }, []);

  const chat = useChat<ChatMessage>({
    id,
    messages: saved,
    transport,
    onData: (part) => {
      if (part.type === "data-notice" && part.data.target === "api") setFailedNow(true);
    },
    onFinish: () => void setTimeout(refresh, 300),
  });
  const { messages, setMessages, sendMessage, regenerate, resumeStream, stop, error } = chat;
  const busy = chat.status === "submitted" || chat.status === "streaming";
  const lost = failedNow || !status.connected || !status.available.api;

  // The browser can show an old copy of this page after Back, and an answer can still run after a reload.
  useEffect(() => {
    let left = false;
    const load = async () => {
      const newest = await get<ChatMessage[]>(`/chats/${id}`);
      if (left) return;
      setMessages(newest);
      if (newest.at(-1)?.role !== "user") return;
      await resumeStream();
      // If the answer ended just before this, there is no stream, but it is saved.
      if (!left) setMessages(await get<ChatMessage[]>(`/chats/${id}`));
    };
    setMode(MODES.find(([value]) => value === localStorage.getItem("mode"))?.[0] ?? "auto");
    load()
      .catch(() => undefined) // The gateway is off. The next question shows the error.
      .finally(() => setLoaded(true));
    return () => {
      left = true;
    };
  }, [id, setMessages, resumeStream]);

  // While the disc is dark, ask when the cloud model is available again.
  useEffect(() => {
    if (!lost || busy) return;
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [lost, busy, refresh]);

  useEffect(() => {
    if (follow.current) scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [messages]);

  const last = messages.at(-1);
  const answer = last?.role === "assistant" ? sections(last.parts) : undefined;
  const target = answer?.sections.at(-1)?.route?.target;
  const usage = answer?.usage;
  const score = usage?.score ?? answer?.sections.find((s) => s.route)?.route?.score;
  const failed = loaded && !busy && (error || usage?.outcome === "failed" || last?.role === "user");

  const ask = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy || !loaded) return;
    const form = event.currentTarget;
    const text = String(new FormData(form).get("question")).trim();
    if (!text) return;
    follow.current = true;
    void sendMessage({ text }, { body: { mode } });
    form.reset();
  };
  const sendOnEnter = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  };
  const selectMode = (value: Mode) => {
    setMode(value);
    localStorage.setItem("mode", value);
  };
  // The answer does not stop when the page closes, so tell the gateway to stop it.
  const stopAnswer = () => fetch(`${GATEWAY}/chat/${id}/stop`, { method: "POST" }).catch(stop);
  const setCloud = async (connected: boolean) => {
    await fetch(`${GATEWAY}/dev/cloud`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ connected }),
    }).catch(() => undefined);
    await refresh();
  };

  return (
    <div className="chat">
      <Skyline requests={requests} streaming={busy && target === "api"} lost={lost} />
      <Header page="Chat">
        {status.dev && (
          <button type="button" className="outline danger" onClick={() => setCloud(!status.connected)}>
            {status.connected ? "Disconnect the cloud" : "Reconnect the cloud"}
          </button>
        )}
        <button type="button" className="outline" onClick={() => router.push(`/c/${crypto.randomUUID()}`)}>
          New chat
        </button>
      </Header>
      <main className="panel">
        <h1 className="sr">Chat</h1>
        <div
          ref={scroller}
          className="conversation"
          role="region"
          aria-label="Conversation"
          tabIndex={0}
          onScroll={({ currentTarget: box }) => {
            follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
          }}
        >
          {messages.length === 0 && (
            <p className="empty">Ask a question. The router selects the local model or the cloud model.</p>
          )}
          {messages.map((message) => {
            if (message.role === "assistant") {
              return (
                <Answer
                  key={message.id}
                  message={message}
                  busy={busy && message === last}
                  traces={status.traces}
                />
              );
            }
            const text = message.parts.map((part) => (part.type === "text" ? part.text : "")).join("");
            return (
              <h2 key={message.id} className={`question turn${text.length > 160 ? " long" : ""}`}>
                {text}
              </h2>
            );
          })}
          {loaded && !busy && !failed && !lost && target === "local" && (
            <button type="button" className="outline try" onClick={() => void regenerate({ body: { mode: "api" } })}>
              Try with the cloud model
            </button>
          )}
          {failed && (
            <div className="failure" role="alert">
              <p>
                {error ? "The gateway does not answer, or the connection was lost." : "No model completed the answer."}{" "}
                Your question is safe.
              </p>
              <button type="button" className="outline" onClick={() => void regenerate({ body: { mode } })}>
                Retry
              </button>
            </div>
          )}
        </div>
        <p className="sr" role="status">
          {busy ? "The model is answering." : usage?.outcome === "ok" ? "The answer is complete." : ""}
        </p>
        <dl className="stats">
          <div>
            <dt>First token</dt>
            <dd>{usage?.firstTokenMs != null ? seconds(usage.firstTokenMs) : "–"}</dd>
          </div>
          <div>
            <dt>Cost</dt>
            <dd>{usage ? dollars(usage.costUsd) : "–"}</dd>
          </div>
          <div>
            <dt>Difficulty</dt>
            <dd>{score?.toFixed(2) ?? "–"}</dd>
          </div>
        </dl>
        <fieldset className="modes">
          <legend className="sr">Model selection</legend>
          {MODES.map(([value, label]) => (
            <label key={value}>
              <input type="radio" name="mode" checked={mode === value} onChange={() => selectMode(value)} />
              {label}
            </label>
          ))}
        </fieldset>
        <form className="composer" onSubmit={ask}>
          <label htmlFor="question" className="sr">
            Your question
          </label>
          <textarea
            id="question"
            name="question"
            rows={1}
            maxLength={100_000}
            placeholder={messages.length ? "Ask the next question" : "Ask a question"}
            onKeyDown={sendOnEnter}
          />
          {busy ? (
            <button type="button" className="stop" onClick={() => void stopAnswer()}>
              Stop
            </button>
          ) : (
            <button>Ask</button>
          )}
        </form>
      </main>
    </div>
  );
}
