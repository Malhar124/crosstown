import type { Metadata } from "next";
import { connection } from "next/server";
import { BigNumber } from "@/components/BigNumber";
import { Header } from "@/components/Header";
import { type Costs, dollars, get, shortModel } from "@/lib/gateway";

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const million = (usd: number) => `$${(usd * 1e6).toFixed(2)}`;

export const metadata: Metadata = {
  title: "Costs",
  description: "The cost of each day, and the saving against the cloud model only.",
};

export default async function CostsPage() {
  await connection();
  const { model, price, days } = await get<Costs>("/costs");
  const total = days.reduce((sum, d) => sum + d.cost_usd, 0);
  const apiOnly = days.reduce((sum, d) => sum + d.api_only_usd, 0);
  const top = Math.max(...days.map((d) => d.api_only_usd), 1e-9);
  const width = 900;
  const step = width / Math.max(days.length, 8);
  const bar = Math.min(28, step / 2 - 4);
  return (
    <>
      <Header page="Costs" />
      <main className="page">
        <h1 className="sr">Costs</h1>
        <BigNumber value={total === 0 ? "$0" : dollars(total)} label="in the last 30 days" />
        <div className="summary">
          <p>in the last 30 days, at list price</p>
          {apiOnly > 0 && (
            <p>
              {dollars(apiOnly)} if the cloud model answered everything:{" "}
              <span className="local">{Math.round((1 - total / apiOnly) * 100)}% saved</span>
            </p>
          )}
        </div>
        {days.length === 0 ? (
          <p className="note">There are no requests in the last 30 days.</p>
        ) : (
          <>
            <p className="key">
              <span>
                <i className="solid" />
                Cost with the router
              </span>
              <span>
                <i />
                Estimate with the cloud model only
              </span>
            </p>
            <svg className="chart" viewBox={`0 0 ${width} 250`} role="img" aria-label="Cost for each day. The table below has the values.">
              <path d={`M0 210H${width}`} stroke="var(--router)" strokeWidth="2" />
              {days.map((d, i) => {
                const x = i * step + 4;
                const real = (d.cost_usd / top) * 180;
                const estimate = (d.api_only_usd / top) * 180;
                return (
                  <g key={d.day}>
                    <rect className="mark" x={x} y={209 - real} width={bar} height={real} fill="var(--cloud-fill)">
                      <title>{`${d.day}: ${dollars(d.cost_usd)} with the router`}</title>
                    </rect>
                    <rect className="mark" x={x + bar + 3} y={209 - estimate} width={bar} height={estimate} fill="var(--bg)" stroke="var(--cloud-fill)" strokeWidth="2">
                      <title>{`${d.day}: ${dollars(d.api_only_usd)} with the cloud model only`}</title>
                    </rect>
                    {(days.length <= 10 || i % 5 === 0) && (
                      <text x={x} y="236">
                        {day.format(new Date(d.day))}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
            <h2>Each day</h2>
            <div className="scroll">
              <table className="rows">
                <thead>
                  <tr>
                    <th scope="col">Day</th>
                    <th scope="col" className="num">Requests</th>
                    <th scope="col" className="num">Router</th>
                    <th scope="col" className="num">Cloud only, estimate</th>
                  </tr>
                </thead>
                <tbody>
                  {days.toReversed().map((d) => (
                    <tr key={d.day}>
                      <td>{day.format(new Date(d.day))}</td>
                      <td className="num">{d.requests}</td>
                      <td className="num">{dollars(d.cost_usd)}</td>
                      <td className="num">{dollars(d.api_only_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
        <p className="note">
          {price
            ? `${shortModel(model)}: ${million(price.input_usd)} for one million input tokens and ${million(price.output_usd)} for one million output tokens (price version ${price.version}). `
            : `There is no list price for ${shortModel(model)}, so its cost shows as free. `}
          The free tier costs $0. The local model has a cost of 0. This does not include electricity. The estimate uses
          the token counts of the local answers.
        </p>
      </main>
    </>
  );
}
