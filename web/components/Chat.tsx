"use client";

import { useChat } from "@ai-sdk/react";
import { DefaultChatTransport } from "ai";
import Link from "next/link";
import { type CSSProperties, type FormEvent, type KeyboardEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { sections } from "@/lib/answer";
import { keepChat } from "@/lib/chat";
import {
  type ChatMessage,
  GATEWAY,
  get,
  LABEL,
  type Mode,
  modelState,
  provider,
  providers,
  refusal,
  type RequestRow,
  shortModel,
  SIZES,
  type Status,
  type Target,
} from "@/lib/gateway";
import { liveBuilding } from "@/lib/skyline";
import { Answer } from "./Answer";
import { Divider, panelWidth } from "./Divider";
import { Header } from "./Header";
import { Icon } from "./Icon";
import { Question } from "./Question";
import { ChatLife } from "./SignIn";
import { Skyline } from "./Skyline";

const EXAMPLES = [
  "Plan three simple dinners for this week.",
  "Explain how compound interest works.",
  "Write a Python function that removes duplicates from a list.",
];

const textOf = (message: ChatMessage) => message.parts.map((part) => (part.type === "text" ? part.text : "")).join("");

// The gateway has the chat history, so send only the question. A retry sends the same message ID.
const transport = new DefaultChatTransport<ChatMessage>({
  api: `${GATEWAY}/chat`,
  prepareSendMessagesRequest: ({ id, messages, body }) => {
    const question = messages.findLast((message) => message.role === "user");
    return { body: { id, mode: body?.mode, message: question } };
  },
});

/** The text below the selection: what happens to the next question. */
function help(mode: Mode, { models, public: open }: Status, closed: Target[], lost: boolean): string {
  if (mode === "local") return `Your questions ${open ? "do not go to a provider" : "stay on this computer"}.`;
  if (lost) return `No cloud model is available now${models.local ? ", so the local model answers" : ""}.`;
  if (mode === "auto") return "Easy questions go to a small model. Hard ones go to a larger model.";
  if (closed.includes(mode)) return `The ${mode} model is not available now, so a different model answers.`;
  const name = models[mode] ?? "";
  return `${shortModel(name)}. Your question and this chat go to ${provider(name) ?? "a test model"}.`;
}

type Props = { id: string; saved: ChatMessage[]; requests: RequestRow[]; status: Status; panel?: string };

export function Chat({ id, saved, requests: savedRequests, status: savedStatus, panel }: Props) {
  const [requests, setRequests] = useState(savedRequests);
  const [status, setStatus] = useState(savedStatus);
  const [mode, setMode] = useState<Mode>();
  const [loaded, setLoaded] = useState(false);
  const [failedNow, setFailedNow] = useState<Target[]>([]);
  const [editing, setEditing] = useState(false);
  const composer = useRef<HTMLTextAreaElement>(null);
  const main = useRef<HTMLElement>(null);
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
      setFailedNow([]);
      return ledger.requests;
    } catch {
      // The gateway is off. The next question shows the error with a Retry button.
    }
  }, []);
  /** The local model can need some seconds after the answer to find the district. */
  const refreshCity = useCallback(async () => {
    for (let i = 0; i < 6; i++) {
      await new Promise((resolve) => setTimeout(resolve, i ? 2000 : 300));
      const newest = (await refresh())?.find((row) => row.chat_id === id);
      if (!newest || newest.district) return;
    }
  }, [id, refresh]);

  const chat = useChat<ChatMessage>({
    id,
    messages: saved,
    transport,
    onData: (part) => {
      if (part.type === "data-notice") setFailedNow((failed) => [...failed, part.data.target]);
    },
    onFinish: () => void refreshCity(),
  });
  const { messages, setMessages, sendMessage, regenerate, resumeStream, stop, error } = chat;
  const busy = chat.status === "submitted" || chat.status === "streaming";
  const { ready, closed, lost, retry, larger } = useMemo(() => modelState(status, failedNow), [status, failedNow]);

  // The browser can show an old copy of this page after Back, and an answer can still run after a reload.
  useEffect(() => {
    keepChat(id);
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
    setMode(SIZES.find((size) => savedStatus.models[size] && size === localStorage.getItem("mode")) ?? "auto");
    load()
      .catch(() => undefined) // The gateway is off. The next question shows the error.
      .finally(() => setLoaded(true));
    // On a phone, the focus would open the keyboard.
    if (matchMedia("(pointer: fine)").matches) composer.current?.focus();
    return () => {
      left = true;
    };
  }, [id, savedStatus.models, setMessages, resumeStream]);

  // While a model is not available, ask when it is available again.
  useEffect(() => {
    if (!closed.length || busy) return;
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [closed, busy, refresh]);

  const followEnd = useCallback(() => {
    if (follow.current) scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, []);
  useEffect(() => {
    if (messages.length) followEnd();
  }, [messages, busy, error, mode, followEnd]);
  /** A new width changes the height of all the text. The paragraph at the top of the view, or the end, stays there. */
  const hold = () => {
    const box = scroller.current;
    const edge = box?.getBoundingClientRect().top ?? 0;
    const blocks = [...(box?.querySelectorAll(".turn, .section, .markdown > *") ?? [])];
    const block = blocks.findLast((each) => each.getBoundingClientRect().top <= edge);
    const top = block?.getBoundingClientRect().top ?? 0;
    const atEnd = follow.current;
    return () => {
      if (atEnd) followEnd();
      else if (box && block?.isConnected) box.scrollTop += block.getBoundingClientRect().top - top;
    };
  };

  const last = messages.at(-1);
  const answer = last?.role === "assistant" ? sections(last.parts) : undefined;
  const target = answer?.sections.at(-1)?.route?.target;
  const next = target && larger(target);
  const nextFromLocal = larger("local");
  const usage = answer?.usage;
  const lastQuestion = messages.findLast((message) => message.role === "user");
  const live =
    last &&
    answer &&
    lastQuestion &&
    liveBuilding(last, id, { id: lastQuestion.id, text: textOf(lastQuestion) }, answer.sections, usage);
  const failed = loaded && !busy && (error || usage?.outcome === "failed" || last?.role === "user");

  /** With a message ID, the text replaces that question and its answer. */
  const send = (text: string, messageId?: string) => {
    if (busy || !loaded || !text.trim()) return false;
    follow.current = true;
    void sendMessage({ text: text.trim(), messageId }, { body: { mode } });
    return true;
  };
  const again = (model = mode) => void regenerate({ body: { mode: model } });
  const ask = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (send(String(new FormData(form).get("question")))) form.reset();
  };
  const edit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (send(String(new FormData(event.currentTarget).get("edited")), lastQuestion?.id)) closeEdit();
  };
  const closeEdit = () => {
    setEditing(false);
    composer.current?.focus();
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
  const stopAnswer = async () => {
    const response = await fetch(`${GATEWAY}/chat/${id}/stop`, { method: "POST" }).catch(() => undefined);
    if (!response?.ok) await stop();
  };
  const setCloud = async (connected: boolean) => {
    await fetch(`${GATEWAY}/dev/cloud`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ connected }),
    }).catch(() => undefined);
    await refresh();
  };

  return (
    <div className="chat" style={{ "--panel": panelWidth(panel) } as CSSProperties}>
      <Skyline requests={requests} chat={id} live={live} asking={busy} models={ready} closed={closed} lost={lost} retry={retry} />
      <Header page="Chat">
        {status.dev && (
          <button type="button" className="outline danger" onClick={() => setCloud(!status.connected)}>
            {status.connected ? "Disconnect the cloud" : "Reconnect the cloud"}
          </button>
        )}
      </Header>
      <main ref={main} className="panel">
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
            <>
              <p className="empty">What do you want to know?</p>
              <div className="examples">
                {EXAMPLES.map((text) => (
                  <button key={text} type="button" className="action" disabled={!loaded} onClick={() => send(text)}>
                    {text}
                  </button>
                ))}
              </div>
              {status.public && (
                <p className="note">
                  This is a prototype. Do not send private data: {providers(status) || "the providers"} can use your
                  questions to improve their products. Other visitors cannot open your chats. <ChatLife status={status} />{" "}
                  <Link href="/privacy">Privacy</Link>
                </p>
              )}
            </>
          )}
          {messages.map((message) => {
            if (message.role === "assistant") {
              return (
                <Answer
                  key={message.id}
                  message={message}
                  busy={busy && message === last}
                  traces={status.traces}
                >
                  {message === last && loaded && !failed && (
                    <>
                      {usage?.cut && (
                        <button type="button" className="action" onClick={() => send("Continue")}>
                          Continue
                        </button>
                      )}
                      <button type="button" className="action" onClick={() => again()}>
                        <Icon name="again" />
                        Answer again
                      </button>
                      {next && (
                        <button type="button" className="action" onClick={() => again(next)}>
                          <Icon name="larger" />
                          Try {LABEL[next]}
                        </button>
                      )}
                    </>
                  )}
                </Answer>
              );
            }
            const text = textOf(message);
            const newest = message === lastQuestion && loaded && !busy;
            if (newest && editing) {
              return (
                <form key={message.id} className="edit turn" onSubmit={edit}>
                  <label htmlFor="edited">Edit your question. The new answer replaces the old one.</label>
                  <textarea
                    id="edited"
                    name="edited"
                    autoFocus
                    maxLength={status.public?.max_question ?? 100_000}
                    defaultValue={text}
                    onKeyDown={(event) => (event.key === "Escape" ? closeEdit() : sendOnEnter(event))}
                  />
                  <div className="actions">
                    <button className="action">Send</button>
                    <button type="button" className="action" onClick={closeEdit}>
                      Cancel
                    </button>
                  </div>
                </form>
              );
            }
            return (
              <Question
                key={message.id}
                text={text}
                onLong={followEnd}
                onToggle={() => {
                  follow.current = false;
                }}
              >
                {newest && (
                  <button type="button" className="action" onClick={() => setEditing(true)}>
                    <Icon name="edit" />
                    Edit
                  </button>
                )}
              </Question>
            );
          })}
          {failed && (
            <div className="failure" role="alert">
              <p>
                {refusal(error) ??
                  `${error ? "The gateway does not answer, or the connection was lost." : "No model completed the answer."} Your question is safe.`}
              </p>
              <div className="actions">
                <button type="button" className="action" onClick={() => again()}>
                  <Icon name="again" />
                  Retry
                </button>
                {!error && nextFromLocal && mode === "local" && (
                  <button type="button" className="action" onClick={() => again(nextFromLocal)}>
                    <Icon name="larger" />
                    Try {LABEL[nextFromLocal]}
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
        <p className="sr" role="status">
          {busy ? "The model is answering." : usage?.outcome === "ok" ? "The answer is complete." : ""}
        </p>
        <fieldset className="modes" aria-describedby="mode-help">
          <legend className="sr">Model selection</legend>
          {(["auto", ...ready] as const).map((value) => (
            <label key={value} className={mode === value ? (value === "auto" ? "router" : value) : undefined}>
              <input type="radio" name="mode" checked={mode === value} onChange={() => selectMode(value)} />
              <span>{value === "auto" ? "Auto" : LABEL[value]}</span>
            </label>
          ))}
        </fieldset>
        <p id="mode-help" className={`mode-help ${mode === "auto" && !lost && messages.length ? "known" : ""}`}>
          {mode && help(mode, status, closed, lost)}
        </p>
        <form className="composer" onSubmit={ask}>
          <label htmlFor="question" className="sr">
            Your question
          </label>
          <textarea
            ref={composer}
            id="question"
            name="question"
            rows={1}
            maxLength={status.public?.max_question ?? 100_000}
            placeholder="Ask a question"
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
      <Divider panel={main} hold={hold} />
    </div>
  );
}
