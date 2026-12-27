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
