import type { Metadata } from "next";
import { connection } from "next/server";
import { Header } from "@/components/Header";
import { dollars, seconds, shortModel } from "@/lib/gateway";
import { load } from "@/lib/server";

type Policy = { quality: number; cost_usd: number; first_token_p50_ms: number; first_token_p95_ms: number; cloud_share: number };
type Results = {
  created: string;
  queries: number;
  models: Record<"local" | "medium" | "judge", string>;
  threshold: number;
  policies: Record<"router" | "local" | "medium", Policy>;
  saving: number;
  loss: { points: number; low: number; high: number };
  curve: { threshold: number; quality: number; cost_usd: number }[];
  targets: { saving: number; loss: number };
};

const ROWS = [
  ["router", "Router", "var(--router)"],
  ["medium", "Medium only", "var(--medium)"],
  ["local", "Local only", "var(--local)"],
] as const;

function Chart({ results }: { results: Results }) {
  const points = [...results.curve.map((c) => c.quality), ...ROWS.map(([key]) => results.policies[key].quality)];
  const low = Math.max(0, Math.floor(Math.min(...points) / 10) * 10 - 10);
  const top = Math.max(results.policies.medium.cost_usd, 1e-9) * 1.1;
  const x = (usd: number) => 60 + (usd / top) * 780;
  const y = (quality: number) => 20 + ((100 - quality) / (100 - low)) * 300;
  const ticks = Array.from({ length: (100 - low) / 10 + 1 }, (_, i) => low + i * 10);
  return (
    <svg className="chart" viewBox="0 0 900 375" role="img" aria-label="Quality and cost for each policy. The table below has the values.">
      {ticks.map((q) => (
        <g key={q}>
          <path d={`M60 ${y(q)}H860`} stroke="var(--line)" />
          <text x="48" y={y(q) + 5} textAnchor="end">
            {q}
          </text>
        </g>
      ))}
      <text x="60" y="362">
        $0
      </text>
      <text x="860" y="362" textAnchor="end">
        Cost of {results.queries} queries: {dollars(top)}
      </text>
      <polyline
        points={results.curve.map((c) => `${x(c.cost_usd)},${y(c.quality)}`).join(" ")}
        fill="none"
        stroke="var(--router)"
        strokeWidth="2"
        strokeDasharray="4 5"
      />
      {results.curve.map((c) => (
        <circle key={c.threshold} className="mark" cx={x(c.cost_usd)} cy={y(c.quality)} r="5" fill="var(--bg)" stroke="var(--router)" strokeWidth="2">
          <title>{`Threshold ${c.threshold}: quality ${c.quality.toFixed(1)}, ${dollars(c.cost_usd)}`}</title>
        </circle>
      ))}
      {ROWS.map(([key, label, color]) => {
        const p = results.policies[key];
        const right = x(p.cost_usd) > 700;
        return (
          <g key={key}>
            <circle className="mark" cx={x(p.cost_usd)} cy={y(p.quality)} r="10" fill={color} stroke="var(--bg)" strokeWidth="2">
              <title>{`${label}: quality ${p.quality.toFixed(1)}, ${dollars(p.cost_usd)}`}</title>
            </circle>
            <text className="label" x={x(p.cost_usd) + (right ? -16 : 16)} y={y(p.quality) + (key === "router" ? 26 : -14)} textAnchor={right ? "end" : "start"}>
              {label}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export const metadata: Metadata = {
  title: "Tests",
  description: "Quality and cost of the router, compared with each model alone.",
};

export default async function TestsPage() {
  await connection();
  const results = await load<Results | null>("/evals");
  return (
    <>
      <Header page="Tests" />
      <main className="page">
        {!results ? (
          <>
            <h1>There are no test results.</h1>
            <p className="note">
              Add <code>GROQ_API_KEY</code> and <code>GEMINI_API_KEY</code> to <code>.env</code>, then run{" "}
              <code>make eval</code>. Each answer is saved, so you can stop and continue.
            </p>
          </>
        ) : (
          <>
            <h1>
              The router costs {Math.round(results.saving * 100)}% less and{" "}
              {results.loss.points >= 0 ? "loses" : "gains"} {Math.abs(results.loss.points).toFixed(1)} quality points.
            </h1>
            <p className="note">
              Compared with the medium model on {results.queries} queries. The 95% confidence interval of the loss is{" "}
              {results.loss.low.toFixed(1)} to {results.loss.high.toFixed(1)} points. Targets: at least{" "}
              {results.targets.saving * 100}% less cost, and a loss of not more than {results.targets.loss} points.
            </p>
            <h2>Quality from 0 to 100, and cost at list price</h2>
            <p className="key">
              {ROWS.map(([key, label, color]) => (
                <span key={key}>
                  <i className="dot" style={{ background: color, borderColor: color }} />
                  {label}
                </span>
              ))}
              <span>
                <i className="dot" style={{ borderColor: "var(--router)" }} />
                Router at other thresholds
              </span>
            </p>
            <Chart results={results} />
            <h2>Values</h2>
            <div className="scroll">
              <table className="rows">
                <thead>
                  <tr>
                    <th scope="col">Policy</th>
                    <th scope="col" className="num">Quality</th>
                    <th scope="col" className="num">Cost</th>
                    <th scope="col" className="num">First token, p50</th>
                    <th scope="col" className="num">First token, p95</th>
                    <th scope="col" className="num">To the cloud</th>
                  </tr>
                </thead>
                <tbody>
                  {ROWS.map(([key, label]) => {
                    const p = results.policies[key];
                    return (
                      <tr key={key}>
                        <td className="model">{label}</td>
                        <td className="num">{p.quality.toFixed(1)}</td>
                        <td className="num">{dollars(p.cost_usd)}</td>
                        <td className="num">{seconds(p.first_token_p50_ms)}</td>
                        <td className="num">{seconds(p.first_token_p95_ms)}</td>
                        <td className="num">{Math.round(p.cloud_share * 100)}%</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="note">
              Threshold {results.threshold}. Local: {shortModel(results.models.local)}. Medium:{" "}
              {shortModel(results.models.medium)}. Judge: {shortModel(results.models.judge)}. Date: {results.created}.
            </p>
          </>
        )}
      </main>
    </>
  );
}
