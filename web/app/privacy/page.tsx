import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { Header } from "@/components/Header";
import { days, providers, type Status } from "@/lib/gateway";
import { load } from "@/lib/server";

export const metadata: Metadata = {
  title: "Privacy",
  description: "What the site stores, how long, and who gets your questions.",
};

export default async function PrivacyPage() {
  await connection();
  const status = await load<Status>("/status");
  const open = status.public;
  const others = providers(status);
  return (
    <>
      <Header page="Privacy" />
      <main className="page">
        <h1>Privacy</h1>
        <p className="note">{open ? "This site is a prototype. Do not send private data." : "This app runs on your computer."}</p>
        <div className="markdown">
          <h2>What the {open ? "site" : "app"} stores</h2>
          <ul>
            <li>Your questions and the answers.</li>
            <li>The time, the model, and the cost of each question.</li>
            {open?.login && (
              <li>
                With a login: your email and the number of your Google account. The site does not ask Google for your name,
                your picture, or your contacts.
              </li>
            )}
            {open && <li>A cookie in your browser, so that no other visitor can open your chats. The site stores only a check value of it.</li>}
            {open && <li>The address of your network, to limit the number of questions in a day. It is only in memory, not in a file.</li>}
            <li>Your browser also keeps your model selection and the width of the chat.</li>
          </ul>
          <h2>How long</h2>
          <ul>
            {!open && <li>Your chats stay in a file on this computer until you delete them.</li>}
            {open && open.guest_days !== open.keep_days && (
              <li>
                A chat without a login: {days(open.guest_days)} after its last question. With a login: {days(open.keep_days)}.
              </li>
            )}
            {open && open.guest_days === open.keep_days && <li>A chat: {days(open.keep_days)} after its last question.</li>}
            {open?.login && (
              <li>
                Your email and account number: until you delete your account, or a maximum of {days(open.keep_days)} after your
                last login or question.
              </li>
            )}
            <li>The time, the model, and the cost stay in the totals, without your text.</li>
            <li>
              You can download or delete your data at any time on the <Link href="/profile">Profile</Link> page.
            </li>
          </ul>
          {others && (
            <>
              <h2>Who gets your questions</h2>
              <ul>
                <li>
                  Your question and the chat before it go to the provider of the model that answers: {others}. They can use
                  them to improve their products.
                </li>
                {status.models.local && <li>The local model runs on this computer, so its questions go to no provider.</li>}
                <li>There are no advertisements and no trackers.</li>
              </ul>
            </>
          )}
        </div>
      </main>
    </>
  );
}
