import "katex/dist/katex.min.css";
import Markdown, { type Options } from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import { markMath, sections } from "@/lib/answer";
import { type ChatMessage, NAME, shortModel, traceUrl } from "@/lib/gateway";

const MARKDOWN: Options = {
  disallowedElements: ["img"],
  // One $ is a price, not mathematics.
  remarkPlugins: [remarkGfm, [remarkMath, { singleDollarTextMath: false }]],
  rehypePlugins: [[rehypeKatex, { strict: false, errorColor: "inherit" }]],
  components: {
    table: ({ children }) => (
      <div className="scroll-x" role="region" aria-label="Table" tabIndex={0}>
        <table>{children}</table>
      </div>
    ),
  },
};

type Props = { message: ChatMessage; busy: boolean; traces: boolean };

/** Shows each model call of one answer. A cut answer stays, and the next model starts below it. */
export function Answer({ message, busy, traces }: Props) {
  const { sections: list, usage } = sections(message.parts);
  return (
    <>
      {list.map(({ route, text, notice }, i) => {
        const cut = notice?.kind === "interrupted";
        const last = i === list.length - 1;
        if (!route || (notice && !text)) {
          return (
            <p key={i} className="notice">
              {notice?.text}
            </p>
          );
        }
        return (
          <section key={i} className="section">
            <h3 className={route.target === "api" ? "cloud" : "local"}>
              {NAME[route.target]}
              {cut && `, stopped after ${notice.tokens} tokens`} <span>{shortModel(route.model)}</span>
            </h3>
            {text ? (
              <div className="markdown">
                <Markdown {...MARKDOWN}>{markMath(text)}</Markdown>
              </div>
            ) : (
              busy && <p className="muted">Waiting for the first token…</p>
            )}
            {cut && <p className="notice">{notice.text}</p>}
            {last && (
              <p className="reason">
                {route.reason}
                {usage?.cut && " The answer reached its length limit."}
                {usage?.outcome === "stopped" && " The answer was stopped."}
                {traces && usage && (
                  <>
                    {" "}
                    <a href={traceUrl(usage.traceId)} target="_blank" rel="noreferrer">
                      Open the trace
                    </a>
                  </>
                )}
              </p>
            )}
          </section>
        );
      })}
    </>
  );
}
