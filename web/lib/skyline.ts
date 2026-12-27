import type { RequestRow, Target } from "./gateway.ts";

/** The drawing always has a height of 900 units. The width follows the shape of the canvas. */
export const HEIGHT = 900;
const GROUND = 752;
const STEP = 82;
const SPEED = 15;
const RADIUS = 104;
/** A canvas cannot read CSS variables. A test compares these values with tokens.css. */
export const COLOR = { bg: "#0b0b0a", api: "#ff4a2e", local: "#4fe07f", router: "#ffc92e", strike: "#cfe6ff" };

export type Building = { height: number; target: Target; complete: boolean; seed: number };

/** 70 units at 0 s to 340 units at 6 s or more. */
export const buildingHeight = (ms: number) => 70 + 270 * Math.min(1, Math.max(0, ms / 6000));

export function toBuilding(row: RequestRow): Building {
  let seed = 0;
  for (const char of row.id) seed = (seed * 31 + char.charCodeAt(0)) % 9973;
  return {
    height: buildingHeight(row.total_ms),
    target: row.answered ?? row.selected,
    complete: row.outcome === "ok",
    seed,
  };
}

const noise = (n: number) => {
  const v = Math.sin(n) * 43758.5453;
  return v - Math.floor(v);
};

/** Puts real requests in the positions of the city. New requests come in at the right side. */
export class City {
  private slots = new Map<number, Building>();
  private next: Building[] = [];
  private known = new Set<string>();
  private all: Building[] = [];
  private turn = 0;

  /** `rows` has the newest request first, as the gateway sends it. */
  update(rows: RequestRow[]) {
    const fresh = rows.filter((row) => !this.known.has(row.id)).reverse();
    if (this.known.size > 0) this.next.push(...fresh.map(toBuilding));
    for (const row of fresh) {
      this.known.add(row.id);
      this.all.push(toBuilding(row));
    }
  }

  /** Fill the visible positions again, with the newest request at the right side. */
  reset() {
    this.slots.clear();
    this.next = [];
  }

  at(slot: number, firstVisible: number, lastVisible: number): Building | undefined {
    if (this.all.length === 0) return undefined;
    if (this.slots.size === 0) {
      for (let i = lastVisible, k = this.all.length - 1; i >= firstVisible && k >= 0; i--, k--) {
        this.slots.set(i, this.all[k]!);
      }
      this.turn = 0;
    }
    if (!this.slots.has(slot) && slot > Math.max(...this.slots.keys())) {
      // The city repeats the old requests when there is no new one.
      this.slots.set(slot, this.next.shift() ?? this.all[this.turn++ % this.all.length]!);
    }
    for (const key of this.slots.keys()) if (key < firstVisible) this.slots.delete(key);
    return this.slots.get(slot);
  }
}

export type Scene = {
  time: number;
  /** 0 is a bright disc, 1 is a dark disc. */
  dark: number;
  falling: boolean;
  /** Seconds after the lightning strike, or undefined. */
  strike?: number;
  still: boolean;
};

export function draw(g: CanvasRenderingContext2D, width: number, scale: number, city: City, scene: Scene) {
  const { time: t, dark } = scene;
  const scroll = scene.still ? 0 : t * SPEED;
  const dx = Math.max(RADIUS + 20, width - 180);
  const dy = 218;
  const line = (n: number) => (g.lineWidth = Math.max(n, 1.1 / scale));
  const seg = (a: number, b: number, x: number, y: number) => {
    g.moveTo(a, b);
    g.lineTo(x, y);
  };

  g.fillStyle = COLOR.bg;
  g.fillRect(0, 0, width, HEIGHT);
  g.lineJoin = "round";
  g.setLineDash([]);

  // The disc is the cloud model.
  g.save();
  g.beginPath();
  g.arc(dx, dy, RADIUS, 0, 7);
  g.clip();
  g.fillStyle = COLOR.api;
  g.globalAlpha = 1 - dark * 0.82;
  for (let i = 0; i < 12; i++) {
    const k = ((i * 18 + (dark > 0.5 || scene.still ? 0 : t * 9)) % 216) / 216;
    g.fillRect(dx - RADIUS, dy - RADIUS + k * RADIUS * 2, RADIUS * 2, 2 + 13 * (1 - k));
  }
  g.restore();
  g.strokeStyle = COLOR.api;
  line(2);
  g.globalAlpha = 1 - dark * 0.55;
  if (dark > 0.5) g.setLineDash([4, 9]);
  g.beginPath();
  g.arc(dx, dy, RADIUS + 10, 0, 7);
  g.stroke();
  g.setLineDash([]);
  g.globalAlpha = 1;

  // One building is one request. Its height is the time that it took.
  line(1.8);
  let roof = GROUND;
  const first = Math.floor(scroll / STEP);
  const last = Math.floor((scroll + width) / STEP) - (scene.still ? 1 : 0);
  for (let i = first; i <= last; i++) {
    const b = city.at(i, first, last);
    if (!b) continue;
    const x = i * STEP - scroll;
    const w = 54 + Math.floor(noise(b.seed * 4.7) * 22);
    const grow = scene.still ? 1 : Math.min(1, Math.max(0, (width - x) / 210));
    const h = b.height * (1 - (1 - grow) ** 3);
    const y = GROUND - h;
    if (x <= dx && x + w >= dx) roof = y;
    g.strokeStyle = COLOR[b.target];
    g.setLineDash(b.complete ? [] : [7, 7]);
    g.beginPath();
    const kind = Math.floor(noise(b.seed * 2.9) * 4);
    if (kind === 0) {
      g.rect(x, y, w, h);
      if (h > 60) {
        g.rect(x + 9, y - 16, w - 18, 16);
        seg(x + w / 2, y - 16, x + w / 2, y - 44);
      }
    } else if (kind === 1) {
      g.rect(x, y, w, h);
      for (let q = y + 14; q < GROUND - 8; q += 14) seg(x + 8, q, x + w - 8, q);
    } else if (kind === 2 && h > 26) {
      g.moveTo(x, GROUND);
      g.lineTo(x, y + 18);
      g.lineTo(x + w * 0.45, y);
      g.lineTo(x + w, y);
      g.lineTo(x + w, GROUND);
      for (let q = x + 12; q < x + w - 5; q += 12) seg(q, y + 26, q, GROUND);
    } else {
      g.rect(x, y, w, h);
      for (let q = y + 12; q < GROUND - 14; q += 22)
        for (let u = x + 9; u < x + w - 12; u += 17) g.rect(u, q, 8, 11);
    }
    g.stroke();
  }
  g.setLineDash([]);

  // Tokens fall from the disc while the cloud model answers.
  if (scene.falling) {
    g.fillStyle = COLOR.router;
    const start = dy + RADIUS + 22;
    for (let i = 0; i < 9; i++) {
      const k = scene.still ? i / 9 : (t * 0.55 + i / 9) % 1;
      const y = start + k * (roof - start - 20);
      g.fillRect(dx - 3 + ((i % 3) - 1) * 15, y, 6, 6 + (i % 2) * 9);
    }
  }

  // The ground is a flat grid.
  g.fillStyle = COLOR.bg;
  g.fillRect(0, GROUND, width, HEIGHT - GROUND);
  g.strokeStyle = COLOR.router;
  line(1.5);
  g.beginPath();
  for (let y = GROUND; y < HEIGHT; y += 27) seg(0, y, width, y);
  for (let x = -(scroll % 27.33); x < width; x += 27.33) seg(x, GROUND, x, HEIGHT);
  g.stroke();
  line(4);
  g.beginPath();
  seg(0, GROUND, width, GROUND);
  g.stroke();

  // One strike when the connection fails.
  const age = scene.strike;
  if (age !== undefined && age < 0.7 && !(age > 0.16 && age < 0.26)) {
    g.strokeStyle = COLOR.strike;
    line(3);
    g.beginPath();
    for (let b = 0; b < 3; b++) {
      let x = dx + (b - 1) * 34;
      let y = dy + 40;
      g.moveTo(x, y);
      for (let k = 1; k < 9; k++) {
        x += (noise(b * 13 + k * 3.7 + Math.floor(age * 9)) - 0.5) * 74;
        y += (GROUND - dy - 40) / 8;
        g.lineTo(x, y);
      }
    }
    g.stroke();
  }
}
