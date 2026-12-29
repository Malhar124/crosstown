import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { firstModel, markMath, sections } from "./answer.ts";
import { byDay, chatPath, keepChat } from "./chat.ts";
import { COLOR, SHAPE_NAMES } from "./draw.ts";
import {
  type Attempt,
  canSignIn,
  chatLife,
  dollars,
  modelState,
  provider,
  providers,
  refusal,
  type RequestRow,
  savedPercent,
  seconds,
  shortModel,
  signInProblem,
  type Status,
  type Target,
  timeline,
  type UsageData,
} from "./gateway.ts";
import { City, DISTRICTS, liveBuilding, night, toBuilding, towerHeight, towerWidth } from "./skyline.ts";

const row = (id: string, change: Partial<RequestRow> = {}): RequestRow => ({
  id,
  total_ms: 3000,
  chat_id: "c",
  created_at: 0,
  query: "q",
  selected: "medium",
  answered: "medium",
  outcome: "ok",
  cost_usd: 0,
  attempts: [call("medium", "ok", 0, 3000, 90)],
  district: "tech",
  building: "server",
  question_id: id,
  asked_at: 0,
  ...change,
});
const call = (target: Target, outcome: Attempt["outcome"], start_ms: number, end_ms: number, output_tokens: number) => ({
  target,
  outcome,
  start_ms,
  first_token_ms: output_tokens ? start_ms + 100 : null,
  end_ms,
  output_tokens,
});
const WIDTH = 700;
/** Runs the city for some seconds, at 30 frames each second. */
const run = (city: City, seconds: number, chat = "c") => {
  for (let i = 0; i < seconds * 30; i++) city.step(1 / 30, WIDTH, chat);
};

test("the height of a tower is its time, and the width is its tokens", () => {
  assert.deepEqual([0, 6, 60].map(towerHeight), [64, 300, 300]);
  assert.deepEqual([0, 450, 9000].map(towerWidth), [40, 62, 62]);
});

test("a lost answer keeps its tower, and the next model has its own time", () => {
  const attempts = [call("medium", "interrupted", 0, 2000, 80), call("local", "ok", 2000, 7000, 60)];
  assert.deepEqual(toBuilding(row("r", { attempts, answered: "local", total_ms: 7000 })).towers, [
    { target: "medium", seconds: 2, tokens: 80 },
    { target: "local", seconds: 5, tokens: 60 },
  ]);
});

test("a model that wrote no text has no tower, and a request without text has one", () => {
  const slow = [call("medium", "failed", 0, 5000, 0), call("local", "ok", 5000, 6000, 10)];
  assert.deepEqual(toBuilding(row("r", { attempts: slow, total_ms: 6000 })).towers, [
    { target: "local", seconds: 6, tokens: 10 },
  ]);
  const failed = toBuilding(row("r", { attempts: slow.slice(0, 1), answered: null, outcome: "failed", total_ms: 5000 }));
  assert.deepEqual([failed.complete, failed.towers], [false, [{ target: "medium", seconds: 5, tokens: 0 }]]);
});

test("an unknown district is the town, and a deleted chat has no building", () => {
  const city = new City();
  city.update([row("a", { district: null, building: null }), row("b", { query: "", district: null, question_id: null })], undefined, false);
  assert.deepEqual([...city.views.keys()], ["a"]);
  assert.deepEqual(toBuilding(row("a", { district: "volcano" })).district, "town");
});

test("the districts do not overlap and keep their order when a new one comes", () => {
  const city = new City();
  const rows = [row("3", { district: "town" }), row("2", { district: "beach" }), row("1", { district: "town" })];
  city.update(rows, undefined, false);
  city.settle(WIDTH, "c");
  assert.deepEqual(city.lots.map((lot) => lot.district), ["beach", "town"]);
  city.update([row("4", { district: "campus" }), ...rows], undefined, false);
  run(city, 2);
  assert.deepEqual(city.lots.map((lot) => lot.district), ["beach", "campus", "town"]);
  for (const [i, lot] of city.lots.entries()) assert.ok(i === 0 || lot.x >= city.lots[i - 1]!.x + city.lots[i - 1]!.width);
  const inTown = ["1", "3"].map((id) => city.views.get(id)!.x);
  assert.ok(inTown[0]! < inTown[1]!, "the oldest request is on the left");
});

test("an empty city has no camera error", () => {
  const city = new City();
  city.update([], undefined, false);
  run(city, 1);
  assert.ok(Number.isFinite(city.camera));
  assert.equal(city.at(10, 10), undefined);
});

const place = { district: "food", building: "bakery", words: ["bread"] };
const part = (target: Target, text: string) => ({ route: { target, model: "m", score: 0, reason: "", place }, text });
const ok = { outcome: "ok" } as UsageData;

test("the train brings the question, the tower grows, and the ledger row takes its place", () => {
  const city = new City();
  city.update([row("old")], undefined, false);
  city.settle(WIDTH, "c");
  city.update([row("old")], undefined, true); // sent, but no answer yet
  run(city, 2);
  assert.equal(city.train?.phase, "decide");
  assert.equal(city.train?.target, undefined);

  const live = (text: string, usage?: UsageData) => liveBuilding({ id: "msg_new" }, "c", { id: "new", text: "bread?" }, [part("local", text)], usage);
  city.update([row("old")], live(""), true);
  city.step(1 / 30, WIDTH, "c");
  assert.deepEqual([city.views.get("new")!.open, city.views.get("new")!.shown[0]!.seconds], [false, 0]);
  run(city, 2);
  const view = city.views.get("new")!;
  assert.deepEqual([view.open, view.building.district, city.train?.target], [true, "food", "local"]);
  city.update([row("old")], live("x".repeat(400)), true);
  run(city, 2);
  assert.ok(Math.abs(view.shown[0]!.tokens - 100) < 1);
  assert.ok(Math.abs(view.shown[0]!.seconds - 4) < 0.3);

  city.update([row("old")], live("x".repeat(400), ok), false); // complete, before the ledger row comes
  assert.equal(city.views.size, 2);
  const saved = row("new", { district: "food", building: "bakery", attempts: [call("local", "ok", 0, 3000, 120)] });
  city.update([saved, row("old")], live("x".repeat(400), ok), false);
  run(city, 8);
  assert.equal(city.views.get("new"), view);
  assert.ok(Math.abs(view.shown[0]!.tokens - 120) < 0.1 && Math.abs(view.shown[0]!.seconds - 3) < 0.1);
  assert.equal(city.train, undefined);
});

test("an old answer from outside the ledger list is not a new building", () => {
  const city = new City();
  city.update([row("old")], liveBuilding({ id: "msg_x" }, "c", { id: "x", text: "q" }, [part("local", "a")], ok), false);
  assert.deepEqual([...city.views.keys()], ["old"]);
});

test("a question without an answer lets the train leave", () => {
  const city = new City();
  city.update([], undefined, true);
  run(city, 1);
  city.update([], undefined, false);
  run(city, 6);
  assert.equal(city.train, undefined);
});

test("a second question opens the building of the first one", () => {
  const city = new City();
  const live = (id: string) => liveBuilding({ id: `msg_${id}` }, "c", { id, text: "q" }, [part("local", "a")]);
  city.update([], undefined, true);
  city.update([], live("one"), true);
  city.update([row("one")], undefined, false);
  city.update([row("one")], undefined, true);
  city.update([row("one")], live("two"), true);
  assert.deepEqual([...city.views.values()].map((view) => view.open), [true, false]);
});

test("a new answer builds its building again on the same place", () => {
  const city = new City();
  const first = row("r1", { question_id: "one", asked_at: 1, district: "food" });
  const other = row("r2", { question_id: "two", asked_at: 2, district: "food", chat_id: "d" });
  city.update([other, first], undefined, false);
  city.settle(WIDTH, "c");
  const view = city.views.get("one")!;
  assert.ok(Math.abs(view.shown[0]!.seconds - 3) < 0.1);

  const live = (text: string, usage?: UsageData, request = "r3") =>
    liveBuilding({ id: `msg_${request}` }, "c", { id: "one", text: "q" }, [part("large", text)], usage);
  city.update([other, first], undefined, true); // sent, but no answer yet
  assert.equal(city.views.get("one"), view);
  city.update([other, first], live("x"), true); // the list still has the old request
  assert.deepEqual([...city.views.keys()], ["one", "two"]);
  assert.deepEqual([view.running, view.open, view.building.towers[0]!.target], [true, false, "large"]);
  const right = () => city.views.get("two")!.x;
  const before = right();
  city.step(1 / 30, WIDTH, "c");
  assert.ok(before - right() < 5, "the building next to it does not jump");
  run(city, 2);
  assert.equal(view.open, true, "the train brings the question again");
  city.update([other, first], live("xx"), true);
  run(city, 1);
  assert.equal(view.open, true);
  assert.ok(Math.abs(view.shown[0]!.seconds - 3) < 0.3, "the time continues with the next words");

  city.update([other, first], live("x", ok), false); // complete, but the list is still old
  assert.deepEqual([...city.views.values()].map((each) => each.building.request), ["r3", "r2"]);
  const saved = row("r3", { question_id: "one", asked_at: 1, district: "food", attempts: [call("large", "ok", 0, 5000, 200)] });
  city.update([saved, other, { ...first, question_id: null, asked_at: null }], live("x", ok), false);
  run(city, 8);
  assert.deepEqual([...city.views.keys()], ["one", "two"], "the newest answer does not move the building");
  assert.equal(city.views.get("one"), view);
  assert.ok(Math.abs(view.shown[0]!.seconds - 3) < 0.1 && Math.abs(view.shown[0]!.tokens - 200) < 0.1);

  city.update([saved, other], undefined, true);
  city.update([saved, other], live("x", undefined, "r4"), true);
  run(city, 2);
  assert.ok(view.open && view.shown[0]!.seconds < 2.1, "the time of the next answer starts at 0");
});

test("without motion the picture is complete immediately", () => {
  const city = new City();
  city.update([], undefined, true);
  city.update([], liveBuilding({ id: "msg_new" }, "c", { id: "new", text: "q" }, [part("local", "x".repeat(40))], ok), true);
  city.settle(WIDTH, "c");
  const view = city.views.get("new")!;
  assert.deepEqual([view.open, view.grow, view.shown[0]!.tokens, city.train], [true, 1, 10, undefined]);
});

test("the camera keeps the city in sight, and a new question ends a manual move", () => {
  const city = new City();
  city.update(Array.from({ length: 40 }, (_, i) => row(`${i}`)), undefined, false);
  city.settle(WIDTH, "c");
  city.panBy(1e6);
  city.step(5, WIDTH, "c");
  assert.ok(city.camera! <= city.total - WIDTH + 41);
  city.panBy(-1e6);
  city.step(5, WIDTH, "c");
  assert.ok(Math.abs(city.camera! + 40) < 1);
  const oldest = city.views.get("39")!;
  assert.equal(city.at(oldest.x - city.camera! + 5, 20)?.id, "39");
  city.update([row("0")], undefined, true);
  assert.equal(city.pan, undefined);
});

test("the city follows a new width immediately, and does not slide after it", () => {
  const city = new City();
  const rows = Array.from({ length: 30 }, (_, i) => row(`r${i}`, { chat_id: `c${i}` }));
  city.update(rows, undefined, false);
  city.settle(900, "c15");
  const place = () => city.views.get("r15")!.x - city.camera!;
  assert.ok(Math.abs(place() - 900 * 0.55) < 1);
  city.resize(900, 400, "c15");
  assert.ok(Math.abs(place() - 400 * 0.55) < 1);
  const camera = city.camera;
  city.step(0.033, 400, "c15");
  assert.ok(Math.abs(city.camera! - camera!) < 0.01);
});

test("the gateway and the city have the same districts and buildings", () => {
  const python = readFileSync(new URL("../../gateway/crosstown/district.py", import.meta.url), "utf8");
  const words = python.slice(python.indexOf("WORDS:"), python.indexOf("PATTERNS"));
  const names = (indent: number) => [...words.matchAll(new RegExp(`^ {${indent}}"([a-z]+)":`, "gm"))].map((match) => match[1]);
  assert.deepEqual(names(4), Object.keys(DISTRICTS));
  const buildings = Object.values(DISTRICTS).flatMap((district) => Object.keys(district.buildings));
  assert.deepEqual(names(8), buildings);
  assert.deepEqual([...SHAPE_NAMES].sort(), buildings.sort());
});

test("the far city has more light at night", () => {
  assert.deepEqual([0, 6, 12, 18.5, 23].map(night), [1, 0.5, 0, 0.5, 1]);
});

test("an interrupted answer has two sections", () => {
  const route = (target: "medium" | "local") => ({ target, model: "m", score: 0.7, reason: "r" });
  const notice = { target: "medium" as const, kind: "interrupted" as const, tokens: 2, text: "lost" };
  const result = sections([
    { type: "data-route", data: route("medium") },
    { type: "text", text: "one two" },
    { type: "data-notice", data: notice },
    { type: "data-route", data: route("local") },
    { type: "text", text: "three" },
  ]);
  assert.deepEqual(
    result.sections.map((s) => [s.route?.target, s.text, s.notice?.kind]),
    [
      ["medium", "one two", "interrupted"],
      ["local", "three", undefined],
    ],
  );
  assert.equal(firstModel(result.sections), "medium");
});

test("a skipped model gives a notice without a route", () => {
  const notice = { target: "medium" as const, kind: "skipped" as const, tokens: 0, text: "pause" };
  const { sections: list } = sections([{ type: "data-notice", data: notice }]);
  assert.deepEqual(list, [{ text: "", notice }]);
  assert.equal(firstModel(list), "medium");
});

test("the model name and its provider are short", () => {
  const names = ["groq/openai/gpt-oss-120b", "openrouter/z-ai/glm-5.3:free", "ollama_chat/llama3.2:3b", "fake-small"];
  assert.deepEqual(names.map(shortModel), ["gpt-oss-120b", "glm-5.3", "llama3.2:3b", "fake-small"]);
  assert.deepEqual(names.map(provider), ["Groq", "OpenRouter", undefined, undefined]);
});

const status = (available: Status["available"], change: Partial<Status> = {}): Status => ({
  dev: false,
  traces: false,
  public: null,
  connected: true,
  models: Object.fromEntries(Object.keys(available).map((target) => [target, "m"])),
  available,
  retry_s: Object.fromEntries(Object.entries(available).map(([target, up]) => [target, up ? 0 : 9])),
  ...change,
});

test("the cloud is lost only when none of its models can answer", () => {
  const all = { local: true, small: true, medium: true, large: true };
  assert.deepEqual(modelState(status(all)).ready, ["local", "small", "medium", "large"]);
  const one = modelState(status({ ...all, small: false }), ["medium"]);
  assert.deepEqual([one.closed, one.lost, one.retry], [["small", "medium"], false, 0]);
  const none = modelState(status({ local: true, small: false, medium: false }));
  assert.deepEqual([none.closed, none.lost, none.retry], [["small", "medium"], true, 9]);
  assert.equal(modelState(status(all, { connected: false })).lost, true);
});

test("a larger model is offered only if it can answer", () => {
  const { larger } = modelState(status({ local: true, small: true, medium: false, large: true }));
  assert.deepEqual((["local", "small", "large"] as const).map(larger), ["small", "large", undefined]);
});

test("the site tells how long a chat stays, and offers a login only if one is possible", () => {
  const open = { max_question: 8000, keep_days: 30, guest_days: 1, login: true, signed_in: false };
  const site = (change: Partial<typeof open> = {}) => status({}, { public: { ...open, ...change } });
  assert.deepEqual([chatLife(site()), canSignIn(site())], ["one day", true]);
  assert.deepEqual([chatLife(site({ signed_in: true })), canSignIn(site({ signed_in: true }))], ["30 days", false]);
  assert.deepEqual([chatLife(site({ login: false, guest_days: 30 })), canSignIn(site({ login: false }))], ["30 days", false]);
  assert.deepEqual([chatLife(status({})), canSignIn(status({}))], [undefined, false]);
});

test("cost text never shows a real cost as zero", () => {
  assert.equal(dollars(0), "Free");
  assert.equal(dollars(0.00024), "$0.00024");
  assert.equal(dollars(0.000001), "<\u00a0$0.00001");
  assert.equal(dollars(1.5), "$1.50");
});

test("the saving is never larger than the real one", () => {
  assert.equal(savedPercent(0.00706, 0.01291), 45);
  assert.equal(savedPercent(0.0001, 1), 99); // 100% only if it costs nothing
  assert.equal(savedPercent(0, 1), 100);
  for (const [cost, largest] of [[1, 1], [2, 1], [0.999, 1], [0, 0]] as const) assert.equal(savedPercent(cost, largest), 0);
});

test("the canvas colors are the design tokens", () => {
  const css = readFileSync(new URL("../app/tokens.css", import.meta.url), "utf8");
  const token = (name: string) => css.match(new RegExp(`--${name}: (#[0-9a-f]{6});`))?.[1];
  for (const [name, value] of Object.entries(COLOR)) assert.equal(value, token(name), name);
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

test("the page shows why the gateway refused a question", () => {
  assert.equal(refusal(new Error('{"detail":"Wait one minute."}')), "Wait one minute.");
  for (const message of ["Failed to fetch", "Internal Server Error", '{"detail":[{"msg":"bad"}]}', "null"]) {
    assert.equal(refusal(new Error(message)), undefined);
  }
  assert.equal(refusal(undefined), undefined);
});

test("the notice names each provider one time", () => {
  const models = { small: "gemini/a", medium: "groq/b", large: "groq/c", local: "ollama_chat/d" };
  assert.equal(providers({ models } as unknown as Status), "Google and Groq");
});

test("the style sheet uses only the spaces, borders, and text sizes of the design system", () => {
  const read = (name: string) => readFileSync(new URL(`../app/${name}`, import.meta.url), "utf8");
  const css = read("globals.css");
  const boxes = css.matchAll(/(?<![a-z-])(?:margin|padding|gap|border|outline|font)[a-z-]*: [^;}]+/g);
  assert.deepEqual([...boxes].map(String).filter((rule) => /\dpx/.test(rule)), []);
  const names = (text: string, pattern: RegExp) => new Set(text.match(pattern));
  const defined = names(read("tokens.css") + css, /--[a-z0-9-]+(?=:)/g);
  assert.deepEqual([...names(css, /(?<=var\()--[a-z0-9-]+/g)].filter((name) => !defined.has(name)), []);
});

test("no link has the internal address of the gateway", () => {
  // `GATEWAY` is the internal address when the server makes the page. Only a fetch in the browser can use it.
  const files = ["../components", "../app"].flatMap((dir) =>
    readdirSync(new URL(dir, import.meta.url), { recursive: true }).map((file) => `${dir}/${file}`),
  );
  const pages = files.filter((file) => file.endsWith(".tsx"));
  assert.ok(pages.length > 10);
  for (const file of pages) {
    assert.doesNotMatch(readFileSync(new URL(file, import.meta.url), "utf8"), /(?:href|src|action)=\{[^}]*GATEWAY/, file);
  }
});

test("a line does not break between a number and its unit", () => {
  assert.equal(seconds(4000), "4.0\u00a0s");
});

test("a login that failed tells its cause, and never shows text from the address", () => {
  assert.match(signInProblem("no-cookie")!, /cookie/);
  assert.match(signInProblem("failed")!, /Try it again/);
  for (const other of [undefined, "", "Call this number", ["failed", "failed"]]) assert.equal(signInProblem(other), undefined);
});

test("all timelines have one scale, and a lost answer is not hidden", () => {
  const attempt = (target: Target, outcome: Attempt["outcome"], start_ms: number, first_token_ms: number | null, end_ms: number): Attempt =>
    ({ target, outcome, start_ms, first_token_ms, end_ms, output_tokens: 1 });
  assert.deepEqual(timeline([attempt("local", "ok", 0, 10_000, 50_000)], 50_000), [{ target: "local", cut: false, wait: 20, answer: 80 }]);
  // A request of 10 s is five times shorter than one of 50 s.
  assert.deepEqual(timeline([attempt("small", "ok", 0, 1000, 10_000)], 50_000), [{ target: "small", cut: false, wait: 2, answer: 18 }]);
  // The time between two models is part of the wait for the second one.
  const two = timeline([attempt("medium", "failed", 0, null, 1000), attempt("local", "stopped", 1500, 2000, 4000)], 10_000);
  assert.deepEqual(two, [{ target: "medium", cut: true, wait: 10, answer: 0 }, { target: "local", cut: true, wait: 10, answer: 20 }]);
  assert.deepEqual(timeline([], 0), []);
});

test("History has one group for each day of the reader, not of the server", () => {
  const at = (iso: string) => ({ updated_at: Date.parse(iso) / 1000 });
  const now = Date.parse("2026-12-29T03:00:00Z");
  const list = [at("2026-12-29T02:00:00Z"), at("2026-12-28T20:00:00Z"), at("2026-12-28T10:00:00Z"), at("2026-12-27T10:00:00Z"), at("2025-12-27T10:00:00Z")];
  const days = (zone: string) => byDay(list, now, zone).map(([day, chats]) => [day, chats.length]);
  assert.deepEqual(days("UTC"), [["Today", 1], ["Yesterday", 2], ["27 December 2026", 1], ["27 December 2025", 1]]);
  assert.deepEqual(days("Asia/Kolkata"), [["Today", 2], ["Yesterday", 1], ["27 December 2026", 1], ["27 December 2025", 1]]);
  assert.deepEqual(byDay([], now, "UTC"), []);
  // Sunday, 8 March 2026, has only 23 hours in New York. It is still yesterday on Monday at 00:30.
  const [day] = byDay([at("2026-03-08T20:00:00Z")], Date.parse("2026-03-09T04:30:00Z"), "America/New_York");
  assert.equal(day?.[0], "Yesterday");
});
