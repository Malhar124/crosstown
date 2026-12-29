import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { BigNumber } from "@/components/BigNumber";
import { Header } from "@/components/Header";
import { Timeline } from "@/components/Timeline";
import { dollars, LABEL, type Month, type RequestRow, seconds, SIZES } from "@/lib/gateway";
import { load } from "@/lib/server";

const time = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function model({ outcome, selected, answered }: RequestRow): [string, string] {
  if (outcome === "stopped") return ["Stopped", "muted"];
  if (!answered) return ["No answer", "muted"];
  if (answered === selected) return [LABEL[answered], answered];
  return [`${LABEL[selected]}, then ${answered}`, "router"];
}

export const metadata: Metadata = {
  title: "Requests",
  description: "The model, time, and cost of each request.",
};

export default async function RequestsPage() {
  await connection();
  const { month, requests } = await load<{ month: Month; requests: RequestRow[] }>("/requests?limit=50");
  const longest = Math.max(1, ...requests.map((row) => row.total_ms));
  return (
    <>
      <Header page="Requests" />
      <main className="page">
        <h1 className="sr">Requests</h1>
        <BigNumber value={String(month.total)} label="requests this month" />
        <div className="summary">
          <p>requests this month</p>
          <p>
            {SIZES.filter((size) => month.answered[size]).map((size, i) => (
              <span key={size} className={size}>
                {i > 0 && ", "}
                {month.answered[size]} {size}
              </span>
            ))}
            {month.changed > 0 && <span className="router">, {month.changed} with a change of model</span>}
            {month.unfinished > 0 && <span className="muted">, {month.unfinished} not completed</span>}
          </p>
          <p>{dollars(month.cost_usd)} in total</p>
        </div>
        {requests.length === 0 ? (
          <p className="note">
            There are no requests. <Link href="/new">Ask the first question.</Link>
          </p>
        ) : (
          <>
            <p className="key">
              <span>
                <i className="wait" />
                Wait
              </span>
              <span>
                <i className="full" />
                Answer
              </span>
              <span>
                <i className="cut" />
                Stopped or lost
              </span>
              <span className="muted">Full width: {seconds(longest)}</span>
            </p>
            <table className="rows requests">
              <caption className="sr">The newest requests</caption>
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Question</th>
                  <th scope="col">Timeline</th>
                  <th scope="col">Model</th>
                  <th scope="col" className="num">Duration</th>
                  <th scope="col" className="num">Cost</th>
                </tr>
              </thead>
              <tbody>
                {requests.map((row) => {
                  const [label, color] = model(row);
                  return (
                    <tr key={row.id}>
                      <td className="time">{time.format(row.created_at * 1000)}</td>
                      <td className="name">
                        {row.query ? (
                          <Link href={`/c/${row.chat_id}`} prefetch={false}>
                            {row.query}
                          </Link>
                        ) : (
                          <span className="muted">Deleted chat</span>
                        )}
                      </td>
                      <td className="bar">
                        <Timeline attempts={row.attempts} longestMs={longest} />
                      </td>
                      <td className={`model ${color}`}>
                        {label}
                        {row.query && !row.question_id && <span className="muted">, replaced</span>}
                      </td>
                      <td className="num">{seconds(row.total_ms)}</td>
                      <td className="num">{dollars(row.cost_usd)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </>
        )}
      </main>
    </>
  );
}
