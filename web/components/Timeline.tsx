import { Fragment } from "react";
import { type Attempt, timeline } from "@/lib/gateway";

/** The length is the time: a thin line is the wait, and a block is the answer. The table has the same facts in words. */
export function Timeline({ attempts, longestMs }: { attempts: Attempt[]; longestMs: number }) {
  return (
    <div className="timeline" aria-hidden="true">
      {timeline(attempts, longestMs).map(({ target, cut, wait, answer }, i) => (
        <Fragment key={i}>
          <i className={`wait ${target}`} style={{ flexBasis: `${wait}%` }} />
          <i className={`${cut ? "cut" : "full"} ${target}`} style={{ flexBasis: `${answer}%` }} />
        </Fragment>
      ))}
    </div>
  );
}
