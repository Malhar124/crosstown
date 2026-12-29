import type { Section } from "./answer.ts";
import type { RequestRow, Target, UsageData } from "./gateway.ts";

/** The gateway selects these names: gateway/crosstown/district.py. A test compares the two lists. */
export const DISTRICTS = {
  beach: { name: "Beach and travel", buildings: { lighthouse: "Lighthouse", shop: "Beach shop", hotel: "Hotel" } },
  tech: { name: "Technology", buildings: { server: "Server tower", lab: "Laboratory", factory: "Factory" } },
  campus: { name: "Campus", buildings: { observatory: "Observatory", library: "Library", school: "School" } },
  finance: { name: "Finance", buildings: { exchange: "Stock exchange", clock: "Clock tower", bank: "Bank" } },
  food: { name: "Food market", buildings: { bakery: "Bakery", restaurant: "Restaurant", stalls: "Market hall" } },
  town: { name: "Town", buildings: { hall: "Town hall", house: "Apartment house" } },
} as const;
export type District = keyof typeof DISTRICTS;
export const BUILDING_NAME: Record<string, string> = Object.assign(
  {},
  ...Object.values(DISTRICTS).map((district) => district.buildings),
);
export const isDistrict = (name: unknown): name is District => typeof name === "string" && Object.hasOwn(DISTRICTS, name);

/** One model call that wrote text. */
export type Tower = { target: Target; seconds: number; tokens: number };
/** One question with its newest answer. A lost answer keeps its unfinished tower, and the next model starts a new
 * one next to it. */
export type Building = {
  /** The ID of the question, so a new answer uses the same place. */
  id: string;
  request: string;
  chat: string;
  query: string;
  district: District;
  kind: string;
  complete: boolean;
  towers: Tower[];
};

/** 64 units at 0 s to 300 units at 6 s or more. */
export const towerHeight = (seconds: number) => 64 + 236 * Math.min(1, Math.max(0, seconds / 6));
/** 40 units for a short answer to 62 units at 450 tokens or more. */
export const towerWidth = (tokens: number) => 40 + 22 * Math.min(1, tokens / 450);

export function toBuilding(row: RequestRow): Building {
  const calls = row.attempts.filter((attempt) => attempt.first_token_ms !== null);
  return {
    id: row.question_id ?? row.id,
    request: row.id,
    chat: row.chat_id,
    query: row.query,
    district: isDistrict(row.district) ? row.district : "town",
    kind: row.building ?? "house",
    complete: row.outcome === "ok",
    towers: calls.length
      ? calls.map(({ target, start_ms, end_ms, output_tokens }) => ({
          target,
          seconds: (calls.length > 1 ? end_ms - start_ms : row.total_ms) / 1000,
          tokens: output_tokens,
        }))
      : [{ target: row.selected, seconds: row.total_ms / 1000, tokens: 0 }],
  };
}

/** The answer that runs now, before the gateway has its ledger row. The city measures its time. */
export function liveBuilding(
  message: { id: string },
  chat: string,
  question: { id: string; text: string },
  sections: Section[],
  usage?: UsageData,
): Building | undefined {
  const routed = sections.filter((section) => section.route);
  const route = routed[0]?.route;
  const last = routed.at(-1);
  if (!route || !last) return undefined;
  return {
    id: question.id,
    request: message.id.replace(/^msg_/, ""),
    chat,
    query: question.text,
    district: isDistrict(route.place?.district) ? route.place.district : "town",
    kind: route.place?.building ?? "house",
    complete: usage?.outcome === "ok",
    towers: routed
      .filter((section) => section.text || section === last)
      // The provider gives the number of tokens at the end. One token is about 4 characters.
      .map(({ route, text }) => ({ target: route!.target, seconds: 0, tokens: Math.ceil(text.length / 4) })),
  };
}

export type View = {
  building: Building;
  /** 0 is no lot, 1 is a full lot. */
  grow: number;
  /** False until the train brings the question. */
  open: boolean;
  running: boolean;
  /** The measured time and the drawn values of each tower. */
  clock: number[];
  shown: { seconds: number; tokens: number }[];
  /** The left side of the last tower. */
  x: number;
};
export type Train = { x: number; phase: "arrive" | "decide" | "go" | "stay" | "leave"; since: number; target?: Target };
export type Lot = { district: District; x: number; width: number };

const SIDE = 46;
const GAP = 24;
const STREET = 40;
export const PAIR = 7;
/** The signal of the router. The train stops in front of it. */
export const signalX = (width: number) => Math.max(84, width * 0.17);
const near = (from: number, to: number, seconds: number, speed: number) =>
  Math.abs(to - from) < 0.01 ? to : from + (to - from) * (1 - Math.exp(-seconds * speed));

/** The real requests in their districts, the train of the open question, and the camera. */
export class City {
  views = new Map<string, View>();
  lots: Lot[] = [];
  total = 0;
  train?: Train;
  camera?: number;
  /** A position that the user selected. A new question removes it. */
  pan?: number;
  private live?: string;
  private asking = false;
  private started = false;

  /** `rows` has the newest request first, as the gateway sends it. An answer that is not in its chat has no building. */
  update(rows: RequestRow[], live: Building | undefined, asking: boolean) {
    if (asking && live) this.live = live.id;
    const known = new Set(rows.map((row) => row.id));
    const current = rows.filter((row) => row.question_id).reverse();
    const buildings = current.sort((a, b) => (a.asked_at ?? 0) - (b.asked_at ?? 0)).map(toBuilding);
    if (live && live.id === this.live && !known.has(live.request)) {
      const place = buildings.findIndex((building) => building.id === live.id);
      buildings.splice(place < 0 ? buildings.length : place, 1, live);
    }

    const views = new Map<string, View>();
    for (const building of buildings) {
      const isLive = building.id === this.live;
      const old = this.views.get(building.id);
      const running = isLive && asking && !known.has(building.request);
      if (old && old.building.request !== building.request) {
        old.clock = []; // a new answer to the same question: build it again from the ground
        old.open &&= !running;
      }
      const view: View = old ?? {
        building,
        grow: this.started ? 0 : 1,
        open: !(isLive && asking),
        running,
        clock: [],
        shown: this.started ? [] : building.towers.map(({ seconds, tokens }) => ({ seconds, tokens })),
        x: 0,
      };
      views.set(building.id, Object.assign(view, { building, running }));
    }
    this.views = views;
    if (asking && !this.asking) {
      this.pan = undefined;
      this.live = live?.id;
      this.train = { x: -10, phase: "arrive", since: 0 };
      for (const view of views.values()) view.open ||= view.building.id !== this.live;
    }
    this.asking = asking;
    this.started = true;
  }

  /** The values of a tower that the ledger does not have yet come from the clock. */
  private goal(view: View, i: number) {
    const tower = view.building.towers[i]!;
    return { seconds: tower.seconds || view.clock[i] || 0, tokens: tower.tokens };
  }

  step(seconds: number, width: number, chat: string) {
    for (const view of this.views.values()) {
      view.grow = Math.min(1, view.grow + seconds * 1.8);
      const last = view.building.towers.length - 1;
      if (view.running) view.clock[last] = (view.clock[last] ?? 0) + seconds;
      view.shown = view.building.towers.map((_, i) => {
        const old = view.shown[i] ?? { seconds: 0, tokens: 0 };
        const goal = view.open ? this.goal(view, i) : { seconds: 0, tokens: 0 };
        return { seconds: near(old.seconds, goal.seconds, seconds, 6), tokens: near(old.tokens, goal.tokens, seconds, 8) };
      });
    }
    this.layout();
    const goal = this.aim(width, chat);
    this.camera = this.camera === undefined ? goal : near(this.camera, goal, seconds, this.pan === undefined ? 4 : 9);
    this.moveTrain(seconds, width);
  }

  /** The final picture, without motion. */
  settle(width: number, chat: string) {
    this.train = undefined;
    for (const view of this.views.values()) {
      view.grow = 1;
      view.open = true;
      view.shown = view.building.towers.map((_, i) => this.goal(view, i));
    }
    this.layout();
    this.camera = this.aim(width, chat);
  }

  private layout() {
    this.lots = [];
    let x = 0;
    for (const district of Object.keys(DISTRICTS) as District[]) {
      const views = [...this.views.values()].filter((view) => view.building.district === district);
      const grow = Math.max(0, ...views.map((view) => view.grow));
      if (grow === 0) continue;
      const start = x;
      x += SIDE * grow;
      for (const view of views) {
        const widths = view.building.towers.map((_, i) => towerWidth(view.shown[i]?.tokens ?? 0));
        const before = widths.slice(0, -1).reduce((sum, width) => sum + width + PAIR, 0);
        view.x = x + before;
        x += (before + widths.at(-1)! + GAP) * view.grow;
      }
      // The name needs about 9 units for each letter.
      const width = Math.max(x - start + (SIDE - GAP) * grow, (DISTRICTS[district].name.length * 9 + 30) * grow);
      this.lots.push({ district, x: start, width });
      x = start + width + STREET * grow;
    }
    this.total = Math.max(0, x - STREET);
  }

  /** The newest building of the open chat, but never an empty place next to the city. */
  private aim(width: number, chat: string) {
    const all = [...this.views.values()];
    const focus =
      (this.live && this.views.get(this.live)) || all.findLast((view) => view.building.chat === chat) || all.at(-1);
    const wanted = this.pan ?? (focus ? focus.x - width * 0.55 : 0);
    if (this.total + 80 <= width) return (this.total - width) / 2;
    return Math.min(this.total - width + 40, Math.max(-40, wanted));
  }

  /** The camera follows a new width immediately, so that the city does not slide after it. */
  resize(from: number, to: number, chat: string) {
    if (this.camera !== undefined) this.camera += this.aim(to, chat) - this.aim(from, chat);
  }

  panTo(x: number) {
    this.pan = x;
  }

  panBy(distance: number) {
    this.pan = this.camera = (this.camera ?? 0) + distance;
  }

  private moveTrain(seconds: number, width: number) {
    const train = this.train;
    if (!train) return;
    train.since += seconds;
    const view = this.live ? this.views.get(this.live) : undefined;
    const next = (phase: Train["phase"]) => Object.assign(train, { phase, since: 0 });
    const stop = signalX(width) - 24;
    if (train.phase === "arrive") {
      train.x = Math.min(stop, train.x + seconds * Math.max(60, (stop - train.x) * 5));
      if (train.x >= stop) next("decide");
    } else if (train.phase === "decide") {
      if (!view && !this.asking) next("leave"); // the gateway gave no answer
      if (view && train.since > 0.3) next("go");
    } else if (train.phase === "go" || train.phase === "stay") {
      if (!view) return void next("leave");
      const goal = view.x - (this.camera ?? 0) + 70;
      train.x = near(train.x, goal, seconds, 5);
      if (train.phase === "go" && (Math.abs(goal - train.x) < 8 || train.since > 1.2)) {
        view.open = true;
        next("stay");
      }
      if (train.phase === "stay" && !this.asking && train.since > 0.6) next("leave");
    } else {
      train.x += seconds * (140 + Math.max(0, train.x) * 0.7);
      if (train.x > width + 130) this.train = undefined;
    }
    // The signal shows the decision only after the train stops.
    if (view && train.phase !== "arrive" && train.phase !== "decide") train.target = view.building.towers.at(-1)!.target;
  }

  /** The building at a position of the scene, or undefined. */
  at(x: number, height: number): Building | undefined {
    const place = x + (this.camera ?? 0);
    for (const view of this.views.values()) {
      const sizes = view.shown.map((tower) => [towerWidth(tower.tokens), towerHeight(tower.seconds)] as const);
      const main = sizes.at(-1);
      if (!main) continue;
      const left = view.x - sizes.slice(0, -1).reduce((sum, [width]) => sum + width + PAIR, 0);
      const top = Math.max(...sizes.map(([, tall]) => tall)) + 30;
      if (place >= left - 4 && place <= view.x + main[0] + 4 && height >= 0 && height <= top) return view.building;
    }
    return undefined;
  }
}

/** 0 during the day and 1 at night. */
export function night(hour: number): number {
  if (hour >= 20 || hour < 5) return 1;
  if (hour >= 7 && hour < 17) return 0;
  return hour < 7 ? (7 - hour) / 2 : (hour - 17) / 3;
}
