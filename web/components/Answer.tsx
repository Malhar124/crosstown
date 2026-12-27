import Markdown from "react-markdown";
import { sections } from "@/lib/answer";
import { type ChatMessage, NAME, shortModel, traceUrl } from "@/lib/gateway";

type Props = { message: ChatMessage; busy: boolean; traces: boolean };

/** Shows each model call of one answer. A cut answer stays, and the next model starts below it. */
export function Answer({ message, busy, traces }: Props) {
  const { sections: list, usage } = sections(message.parts);
  return (
    <>
      {list.map(({ route, text, notice }, i) => {
        const cut = notice?.kind === "interrupted" || notice?.kind === "stopped";
        const last = i === list.length - 1;
        if (!route || (notice && !text)) {
          return (
            <p key={i} className="notice">
              {notice?.kind === "stopped" ? "You stopped the answer." : notice?.text}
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
                <Markdown disallowedElements={["img"]}>{text}</Markdown>
              </div>
            ) : (
              <p className="muted">{busy ? "Waiting for the first token…" : "You stopped the answer."}</p>
            )}
            {notice?.kind === "interrupted" && <p className="notice">{notice.text}</p>}
            {last && (
              <p className="reason">
                {route.reason}
                {usage?.cut && " The answer reached its length limit."}
                {last && !busy && !usage && text && " You stopped the answer."}
                {usage?.outcome === "stopped" && " You stopped the answer."}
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
