import type { ReactNode } from "react";
import type { Attempt } from "@/lib/gateway";

const WIDTH = 540;
const BLOCKS = [12, 46, 34, 20, 46, 6, 34, 12, 20];

/** Yellow is the router, a gap is the wait, blocks are the answer, a checkered end is a cut answer. */
export function Timeline({ attempts, totalMs }: { attempts: Attempt[]; totalMs: number }) {
  // 6 s fills the row. A longer request is made smaller to fit.
  const scale = (WIDTH - 60 * attempts.length) / Math.max(6000, totalMs);
  const shapes: ReactNode[] = [];
  let x = 0;
  attempts.forEach((attempt, n) => {
    const color = attempt.target === "api" ? "var(--cloud-fill)" : "var(--local)";
    shapes.push(<rect key={`r${n}`} x={x} width="9" height="30" fill="var(--router)" />);
    x += 14 + ((attempt.first_token_ms ?? attempt.end_ms) - attempt.start_ms) * scale;
    const cut = attempt.outcome !== "ok";
    if (attempt.first_token_ms !== null) {
      const end = x + (attempt.end_ms - attempt.first_token_ms) * scale;
      for (let i = n; x < end; i++) {
        const width = Math.max(3, Math.min(BLOCKS[i % BLOCKS.length]!, end - x));
        shapes.push(<rect key={`b${n}-${i}`} x={x} width={width} height="30" fill={color} />);
        x += width + 5;
      }
    }
    if (cut) {
      for (let c = 0; c < 6; c++)
        for (let r = c % 2; r < 5; r += 2)
          shapes.push(<rect key={`c${n}-${c}-${r}`} x={x + c * 6} y={r * 6} width="6" height="6" fill={color} />);
      x += 46;
    } else {
      shapes.push(<circle key={`e${n}`} cx={x + 17} cy="15" r="15" fill={color} />);
      x += 40;
    }
  });
  return (
    <svg viewBox={`0 0 ${WIDTH} 30`} width={WIDTH} height="30" aria-hidden="true" style={{ display: "block" }}>
      {shapes}
    </svg>
  );
}
