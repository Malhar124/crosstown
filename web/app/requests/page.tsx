import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { BigNumber } from "@/components/BigNumber";
import { Header } from "@/components/Header";
import { Timeline } from "@/components/Timeline";
import { dollars, get, type Month, type RequestRow, seconds } from "@/lib/gateway";

const time = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function model({ outcome, selected, answered }: RequestRow): [string, string] {
  if (outcome === "stopped") return ["Stopped", "muted"];
  if (!answered) return ["No answer", "cloud"];
  if (answered === selected) return answered === "api" ? ["Cloud", "cloud"] : ["Local", "local"];
  return [answered === "local" ? "Cloud, then local" : "Local, then cloud", "router"];
}

export const metadata: Metadata = {
  title: "Requests",
  description: "The model, time, and cost of each request.",
};

export default async function RequestsPage() {
  await connection();
  const { month, requests } = await get<{ month: Month; requests: RequestRow[] }>("/requests?limit=50");
  return (
    <>
      <Header page="Requests" />
      <main className="page">
        <h1 className="sr">Requests</h1>
        <BigNumber value={String(month.total)} label="requests this month" />
        <div className="summary">
          <p>requests this month</p>
          <p>
            <span className="local">{month.local} local</span>, <span className="cloud">{month.api} cloud</span>
            {month.api_local > 0 && <span className="router">, {month.api_local} cloud, then local</span>}
            {month.local_api > 0 && <span className="router">, {month.local_api} local, then cloud</span>}
            {month.unfinished > 0 && <span className="muted">, {month.unfinished} not completed</span>}
          </p>
          <p>{dollars(month.cost_usd)} in total</p>
        </div>
        {requests.length === 0 ? (
          <p className="note">
            There are no requests. <Link href="/new">Ask the first question.</Link>
          </p>
        ) : (
          <table className="rows requests">
            <caption className="sr">The newest requests</caption>
            <thead className="sr">
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Question</th>
                <th scope="col">Timeline</th>
                <th scope="col">Model</th>
                <th scope="col">Duration</th>
                <th scope="col">Cost</th>
              </tr>
            </thead>
            <tbody>
              {requests.map((row, i) => {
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
                      <div className="wipe" style={{ animationDelay: `${Math.min(i, 12) * 110}ms` }}>
                        <Timeline attempts={row.attempts} totalMs={row.total_ms} />
                      </div>
                    </td>
                    <td className={`model ${color}`}>{label}</td>
                    <td className="num">{seconds(row.total_ms)}</td>
                    <td className="num">{dollars(row.cost_usd)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        <p className="note">
          Yellow is the router. A gap is the time before the first token. Blocks are the answer. A checkered end is a
          stopped or lost answer.
        </p>
      </main>
    </>
  );
}
