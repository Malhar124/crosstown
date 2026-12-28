import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { markMath, sections } from "./answer.ts";
import { chatPath, keepChat } from "./chat.ts";
import { dollars, type RequestRow } from "./gateway.ts";
import { buildingHeight, City, COLOR } from "./skyline.ts";

const row = (id: string, total_ms: number): RequestRow => ({
  id,
  total_ms,
  chat_id: "c",
  created_at: 0,
  query: "q",
  selected: "api",
  answered: "local",
  outcome: "ok",
  cost_usd: 0,
  attempts: [],
});

test("building height is 70 at 0 s and 340 at 6 s or more", () => {
  assert.equal(buildingHeight(0), 70);
  assert.equal(buildingHeight(6000), 340);
  assert.equal(buildingHeight(60_000), 340);
});

test("the newest request is at the right side, and a new one comes in next", () => {
  const city = new City();
  city.update([row("new", 6000), row("old", 0)]);
  assert.equal(city.at(9, 0, 9)?.height, 340);
  assert.equal(city.at(8, 0, 9)?.height, 70);
  assert.equal(city.at(7, 0, 9), undefined);
  city.update([row("newest", 3000), row("new", 6000), row("old", 0)]);
  assert.equal(city.at(10, 1, 10)?.height, 205);
  assert.equal(city.at(11, 2, 11)?.height, 70); // no new request: the city repeats
});

test("a city with no requests is empty", () => {
  assert.equal(new City().at(0, 0, 9), undefined);
});

test("an interrupted answer has two sections", () => {
  const route = (target: "api" | "local") => ({ target, model: "m", score: 0.7, reason: "r" });
  const notice = { target: "api" as const, kind: "interrupted" as const, tokens: 2, text: "lost" };
  const result = sections([
    { type: "data-route", data: route("api") },
    { type: "text", text: "one two" },
    { type: "data-notice", data: notice },
    { type: "data-route", data: route("local") },
    { type: "text", text: "three" },
  ]);
  assert.deepEqual(
    result.sections.map((s) => [s.route?.target, s.text, s.notice?.kind]),
    [
      ["api", "one two", "interrupted"],
      ["local", "three", undefined],
    ],
  );
});

test("a skipped model gives a notice without a route", () => {
  const notice = { target: "api" as const, kind: "skipped" as const, tokens: 0, text: "pause" };
  assert.deepEqual(sections([{ type: "data-notice", data: notice }]).sections, [{ text: "", notice }]);
});

test("cost text never shows a real cost as zero", () => {
  assert.equal(dollars(0), "Free");
  assert.equal(dollars(0.00024), "$0.00024");
  assert.equal(dollars(0.000001), "< $0.00001");
  assert.equal(dollars(1.5), "$1.50");
});

test("the canvas colors are the design tokens", () => {
  const css = readFileSync(new URL("../app/tokens.css", import.meta.url), "utf8");
  const token = (name: string) => css.match(new RegExp(`--${name}: (#[0-9a-f]{6});`))?.[1];
  const { api, ...same } = COLOR;
  assert.equal(api, token("cloud"));
  for (const [name, value] of Object.entries(same)) assert.equal(value, token(name), name);
});

test("LaTeX delimiters change to the ones that the Markdown parser knows", () => {
  assert.equal(markMath(String.raw`Area \(A = \$5\) is`), String.raw`Area $$ A = \$5 $$ is`);
  assert.equal(markMath("So\n\\[\nx = 1\n- 2 \\\\[4pt]\n\\]\nend"), "So\n$$\nx = 1 - 2 \\\\[4pt]\n$$\nend");
  assert.equal(markMath("1. Add\n   \\[ x \\]"), "1. Add\n   $$\n   x\n   $$");
  assert.equal(markMath(String.raw`So \[ x \] is`), "So $$ x $$ is");
});

test("code and prices are not mathematics", () => {
  for (const text of ["`\\(a\\)`", "```js\n\\[ a \\]\n```", "```js\n\\[ a \\]", "It costs $5 or $6.", "\\( open"]) {
    assert.equal(markMath(text), text);
  }
});

test("the Chat link returns to the open chat, also when it has no question", () => {
  const saved = new Map<string, string>();
  Object.defineProperty(globalThis, "sessionStorage", {
    configurable: true,
    value: { getItem: (key: string) => saved.get(key) ?? null, setItem: (key: string, value: string) => saved.set(key, value) },
  });
  assert.equal(chatPath(), "/"); // the first visit: the gateway selects the last chat
  keepChat("old");
  keepChat("new");
  assert.equal(chatPath(), "/c/new");
});
