import "katex/dist/katex.min.css";
import { Component, type ComponentProps, type ReactNode, useRef, useSyncExternalStore } from "react";
import Markdown, { type Options } from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import { firstModel, markMath, sections } from "@/lib/answer";
import { type ChatMessage, dollars, LABEL, provider, seconds, shortModel, traceUrl } from "@/lib/gateway";
import { DISTRICTS, isDistrict } from "@/lib/skyline";
import { CopyButton } from "./CopyButton";

function CodeBlock({ children }: ComponentProps<"pre">) {
  const code = useRef<HTMLPreElement>(null);
  return (
    <div className="code">
      <CopyButton name="the code" text={() => code.current?.textContent ?? ""} />
      <pre ref={code}>{children}</pre>
    </div>
  );
}

const MARKDOWN: Options = {
  disallowedElements: ["img"],
  // One $ is a price, not mathematics.
  remarkPlugins: [remarkGfm, [remarkMath, { singleDollarTextMath: false }]],
  rehypePlugins: [[rehypeKatex, { strict: false, errorColor: "inherit" }]],
  components: {
    pre: CodeBlock,
    table: ({ children }) => (
      <div className="scroll-x" role="region" aria-label="Table" tabIndex={0}>
        <table>{children}</table>
      </div>
    ),
  },
};

/** Shows the plain text if the formatter fails, for example for a thousand nested quotes. */
class Formatted extends Component<{ text: string }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError = () => ({ failed: true });
  render() {
    const { text } = this.props;
    return this.state.failed ? <p className="plain">{text}</p> : <Markdown {...MARKDOWN}>{markMath(text)}</Markdown>;
  }
}

const never = () => () => {};
/** The formatter needs seconds for some texts, and all visitors share the server. So only the browser formats. */
function AnswerText({ text }: { text: string }) {
  const inBrowser = useSyncExternalStore(never, () => true, () => false);
  return <div className="markdown">{inBrowser ? <Formatted text={text} /> : <p className="plain">{text}</p>}</div>;
}

/** `children` are more buttons for this answer. */
type Props = { message: ChatMessage; busy: boolean; traces: boolean; children?: ReactNode };

/** Shows each model call of one answer. A cut answer stays, and the next model starts below it. */
export function Answer({ message, busy, traces, children }: Props) {
  const { sections: list, usage } = sections(message.parts);
  const first = firstModel(list);
  // The first reason tells why the router selected this model. Later ones only tell that a model failed.
  const reason = list.find((section) => section.route)?.route?.reason ?? "";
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
            <h3 className={route.target}>
              {LABEL[route.target]} model
              {cut && `, stopped after ${notice.tokens} tokens`}{" "}
              <span>{[shortModel(route.model), provider(route.model)].filter(Boolean).join(", ")}</span>
            </h3>
            {text ? (
              <AnswerText text={text} />
            ) : (
              busy && <p className="muted">The model is starting…</p>
            )}
            {cut && <p className="notice">{notice.text}</p>}
            {last && (
              <>
                {usage?.cut && <p className="notice">The answer reached its length limit.</p>}
                {usage?.outcome === "stopped" && <p className="notice">The answer was stopped.</p>}
                <p className="result">
                  {first && first !== route.target ? (
                    <b className="router">
                      {LABEL[first]}, then {route.target}.
                    </b>
                  ) : (
                    <b className={route.target}>{LABEL[route.target]} model.</b>
                  )}{" "}
                  {reason.replace(/^You selected the \w+ model\./, "Your selection.")}
                  {usage && ` ${seconds(usage.totalMs)}, ${dollars(usage.costUsd)}`}
                </p>
                {!busy && (
                  <div className="actions">
                    {text && <CopyButton name="the answer" text={() => text} />}
                    {children}
                  </div>
                )}
                <details className="details">
                  <summary>Details</summary>
                  <dl>
                    <dt>Difficulty, from 0 to 1</dt>
                    <dd>{route.score.toFixed(2)}</dd>
                    {isDistrict(route.place?.district) && route.place.words.length > 0 && (
                      <>
                        <dt>Subject</dt>
                        <dd>
                          {DISTRICTS[route.place.district].name}, because of “{route.place.words.join("”, “")}”
                        </dd>
                      </>
                    )}
                    {usage && (
                      <>
                        <dt>First word after</dt>
                        <dd>{usage.firstTokenMs === null ? "–" : seconds(usage.firstTokenMs)}</dd>
                      </>
                    )}
                  </dl>
                  {traces && usage && (
                    <a href={traceUrl(usage.traceId)} target="_blank" rel="noreferrer">
                      Open the trace
                    </a>
                  )}
                </details>
              </>
            )}
          </section>
        );
      })}
    </>
  );
}
