"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { forgetChat } from "@/lib/chat";
import { canSignIn, chatLife, days, GATEWAY, type Profile as Data, type Status } from "@/lib/gateway";
import { Icon } from "./Icon";
import { SignIn } from "./SignIn";

const chats = (count: number) => (count === 1 ? "1 chat" : `${count} chats`);

/** The second step of an action that you cannot undo. */
function Delete({ name, warning, onDelete }: { name: string; warning: string; onDelete: () => void }) {
  const [open, setOpen] = useState(false);
  if (!open) {
    return (
      <button type="button" className="action" onClick={() => setOpen(true)}>
        <Icon name="delete" />
        {name}
      </button>
    );
  }
  return (
    <div role="group" aria-label={name}>
      <p>{warning} You cannot undo this.</p>
      <div className="actions">
        <button type="button" className="action danger" onClick={onDelete}>
          <Icon name="delete" />
          Delete forever
        </button>
        <button type="button" className="action" autoFocus onClick={() => setOpen(false)}>
          Keep
        </button>
      </div>
    </div>
  );
}

type Props = { profile: Data; status: Status; problem?: string };

export function Profile({ profile, status, problem }: Props) {
  const router = useRouter();
  const result = useRef<HTMLParagraphElement>(null);
  const [message, setMessage] = useState("");
  const { email, questions, limit } = profile;
  const open = status.public;

  const send = async (method: string, path: string, done: string) => {
    const response = await fetch(GATEWAY + path, { method }).catch(() => undefined);
    if (response?.ok) {
      forgetChat(); // its chat is deleted, or it belongs to the account
      router.refresh();
    }
    setMessage(response?.ok ? done : "The gateway did not answer. Load the page again, then try it again.");
    result.current?.focus();
  };

  return (
    <>
      <p ref={result} className="note" role="status" tabIndex={-1}>
        {message}
      </p>
      {problem && !email && !message && (
        <p className="failure" role="alert">
          {problem}
        </p>
      )}
      {(!open || open.login) && (
        <section>
          <h2>Account</h2>
          {!open && <p>This app runs on your computer, so it needs no login.</p>}
          {email && (
            <>
              <p>{email}</p>
              <p className="note">You have the same chats on each device where you sign in.</p>
              <div className="actions">
                <button type="button" className="action" onClick={() => void send("POST", "/logout", "You are logged out.")}>
                  Log out
                </button>
              </div>
            </>
          )}
          {canSignIn(status) && (
            <>
              <p>
                Sign in to keep your chats for {days(open!.keep_days)}, and to have them on each device. You can use the
                site without it.{profile.chats > 0 && " The chats of this browser move to your account."}
              </p>
              <div className="actions">
                <SignIn />
              </div>
            </>
          )}
        </section>
      )}
      <section>
        <h2>Your use</h2>
        <p>
          {limit === null ? questions : `${questions} of ${limit}`} {(limit ?? questions) === 1 ? "question" : "questions"} in
          the last 24 hours. <Link href="/requests">See each question</Link>
        </p>
      </section>
      <section>
        <h2>Your data</h2>
        <p>
          {profile.chats ? `You have ${chats(profile.chats)}. ` : "You have no saved chats. "}
          {open
            ? `The site deletes a chat ${chatLife(status)} after its last question. `
            : "The chats stay on this computer until you delete them. "}
          <Link href="/privacy">Privacy</Link>
        </p>
        <div className="actions">
          {profile.chats > 0 && (
            <a className="action" href="/api/export" download>
              Download your data
            </a>
          )}
          {profile.chats > 0 && (
            <Delete
              key={profile.chats}
              name="Delete all chats"
              warning={`This deletes ${chats(profile.chats)}. Their time and cost stay in the totals.`}
              onDelete={() => void send("DELETE", "/chats", "All chats are deleted.")}
            />
          )}
          {email && (
            <Delete
              name="Delete account"
              warning={`This deletes your account${profile.chats ? ` and ${chats(profile.chats)}` : ""}.`}
              onDelete={() => void send("DELETE", "/account", "Your account is deleted.")}
            />
          )}
        </div>
      </section>
    </>
  );
}
