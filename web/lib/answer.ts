import type { ChatMessage, NoticeData, RouteData, UsageData } from "./gateway.ts";

export type Section = { route?: RouteData; text: string; notice?: NoticeData };

/** One section for each model call. A skipped call has a notice only. */
export function sections(parts: ChatMessage["parts"]): { sections: Section[]; usage?: UsageData } {
  const result: Section[] = [];
  let usage: UsageData | undefined;
  for (const part of parts) {
    const last = result.at(-1);
    if (part.type === "data-route") result.push({ route: part.data, text: "" });
    else if (part.type === "text" && last) last.text += part.text;
    else if (part.type === "data-notice") {
      if (last?.route && !last.notice) last.notice = part.data;
      else result.push({ text: "", notice: part.data });
    } else if (part.type === "data-usage") usage = part.data;
  }
  return { sections: result, usage };
}

/** The model that the router selected. A different one can complete the answer. */
export const firstModel = ([first]: Section[]) => first?.route?.target ?? first?.notice?.target;

// Code first, so that LaTeX in code stays as it is. A code block can be open during a stream.
const MATH = /```[\s\S]*?(?:```|$(?![\s\S]))|`[^`\n]+`|^([ \t]*)\\\[([\s\S]+?)\\\][ \t]*$|(?<!\\)\\\[([\s\S]+?)\\\]|(?<!\\)\\\(([\s\S]+?)\\\)/gm;

/** Models write \( \) and \[ \]. The Markdown parser knows only $$, and a line in a formula can look like a list. */
export function markMath(text: string): string {
  return text.replace(MATH, (all, indent = "", block, inBrackets, inParens) => {
    const formula = (block ?? inBrackets ?? inParens)?.replace(/\s*\n\s*/g, " ").trim();
    if (!formula) return all;
    return block ? `${indent}$$\n${indent}${formula}\n${indent}$$` : `$$ ${formula} $$`;
  });
}
