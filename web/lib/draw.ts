import { LABEL, SIZES, type Target } from "./gateway.ts";
import { BUILDING_NAME, type City, DISTRICTS, type Lot, PAIR, signalX, towerHeight, towerWidth, type View } from "./skyline.ts";

/** A canvas cannot read CSS variables. A test compares these values with tokens.css. */
export const COLOR = {
  bg: "#0b0b0a",
  far: "#141312",
  surface: "#1c1b19",
  line: "#34332f",
  muted: "#cbc6b6",
  text: "#f3efe2",
  local: "#4fe07f",
  small: "#4d8dff",
  medium: "#ff4a2e",
  large: "#e7a6ff",
  router: "#ffc92e",
  strike: "#cfe6ff",
};
type Palette = typeof COLOR;

/** The colors at 34% on the background: other chats are dark, and overlapping lines stay clean. */
const DARK = Object.fromEntries(
  Object.entries(COLOR).map(([name, color]) => {
    const mix = (i: number) => {
      const channel = (hex: string) => Number.parseInt(hex.slice(i, i + 2), 16);
      return Math.round(channel(color) * 0.34 + channel(COLOR.bg) * 0.66).toString(16).padStart(2, "0");
    };
    return [name, `#${mix(1)}${mix(3)}${mix(5)}`];
  }),
) as Palette;

/** The scene has 650 units from top to bottom. The buildings stand at `GROUND`. */
const HEIGHT = 650;
export const GROUND = 548;
const TRUNK = GROUND + 30;
const TRACK: Record<Target, number> = { large: GROUND + 9, medium: GROUND + 20, small: GROUND + 31, local: GROUND + 42 };
export const SIGN = { top: GROUND + 55, height: 27 };
const STREET = 46;
/** The far city repeats after this distance. */
const PERIOD = STREET * 24;

export type Frame = { width: number; top: number; scale: number };

/** On a small screen the canvas is a strip: it shows only the buildings and the tracks. */
export function frame(width: number, height: number): Frame {
  const strip = height < 300;
  const scale = strip ? height / 390 : Math.min(1.35, height / HEIGHT);
  return { width: width / scale, top: strip ? GROUND - 340 : HEIGHT - height / scale, scale };
}

export type Scene = Frame & {
  city: City;
  /** Seconds. */
  time: number;
  /** 0 is a bright disc, 1 is a dark disc. */
  dark: number;
  /** 0 during the day and 1 at night. */
  night: number;
  /** The models that are set up, and the ones of them that are not available. */
  models: Target[];
  closed: Target[];
  /** No cloud model is available. `retry` is the time until the next try. */
  lost: boolean;
  retry: number;
  /** Seconds after the lightning strike, or undefined. */
  strike?: number;
  chat: string;
  hover?: string;
  font: string;
  far: HTMLCanvasElement[];
};

const noise = (n: number) => {
  const v = Math.sin(n * 12.9898) * 43758.5453;
  return v - Math.floor(v);
};
type G = CanvasRenderingContext2D;
const fill = (g: G, x: number, y: number, w: number, h: number, color: string) => {
  g.fillStyle = color;
  g.fillRect(x, y, w, h);
};
/** One line through the points x, y, x, y, and so on. */
const path = (g: G, ...points: number[]) => {
  for (let i = 0; i < points.length; i += 2) {
    if (i === 0) g.moveTo(points[0]!, points[1]!);
    else g.lineTo(points[i]!, points[i + 1]!);
  }
};
const arc = (g: G, x: number, y: number, radius: number, from = 0, to = Math.PI * 2) => {
  g.moveTo(x + radius * Math.cos(from), y + radius * Math.sin(from));
  g.arc(x, y, radius, from, to);
};

/** Draws the two layers of the far city one time. Each frame only moves them. */
export function drawFar(scale: number, night: number): HTMLCanvasElement[] {
  return [
    { seed: 3, color: COLOR.far, base: 100, more: 170, lights: 0 },
    { seed: 11, color: COLOR.surface, base: 40, more: 120, lights: night * 0.42 },
  ].map(({ seed, color, base, more, lights }) => {
    const layer = document.createElement("canvas");
    const tall = base + more + 20;
    layer.width = Math.ceil(PERIOD * scale);
    layer.height = Math.ceil(tall * scale);
    const g = layer.getContext("2d")!;
    g.setTransform(layer.width / PERIOD, 0, 0, layer.height / tall, 0, 0);
    for (let i = 0; i < PERIOD / STREET; i++) {
      const h = base + more * noise(seed + i);
      const x = i * STREET;
      const w = 30 + 16 * noise(seed * 3 + i);
      fill(g, x, tall - h, w, h, color);
      if (noise(seed + i * 7) > 0.55) fill(g, x + w / 2 - 1, tall - h - 16, 2, 16, color);
      for (let column = 0; column < 3; column++)
        for (let row = 0; row < h / 14 - 2; row++)
          if (noise(seed + i * 31 + column * 7 + row) < lights)
            fill(g, x + 6 + column * 10, tall - h + 10 + row * 14, 3, 4, COLOR.line);
    }
    return layer;
  });
}

type Shape = {
  /** Each part has a side margin, a start, and an end, as parts of the width and the height. */
  parts?: [number, number, number][];
  windows: "rows" | "wide" | "tall";
  base?: "awning" | "steps";
  roof: (g: G, x: number, width: number, top: number, color: string, colors: Palette, time: number) => void;
};
const WHOLE: [number, number, number][] = [[0, 0, 1]];

const pediment = (g: G, x: number, w: number, top: number) =>
  path(g, x - 4, top, x + w / 2, top - 19, x + w + 4, top, x - 4, top);

const SHAPES: Record<string, Shape> = {
  hotel: {
    windows: "wide",
    roof: (g, x, w, top) => {
      for (const part of [0.28, 0.72]) {
        const m = x + w * part;
        path(g, m, top, m, top - 14);
        arc(g, m, top - 13, 8, Math.PI);
        path(g, m - 8, top - 13, m + 8, top - 13);
      }
    },
  },
  lighthouse: {
    parts: [[0.12, 0, 0.5], [0.2, 0.5, 0.86], [0.29, 0.86, 1]],
    windows: "rows",
    roof: (g, x, w, top, _, colors, time) => {
      const m = x + w / 2;
      g.rect(m - 8, top - 13, 16, 13);
      path(g, m - 11, top - 13, m, top - 23, m + 11, top - 13, m - 11, top - 13);
      fill(g, m - 4, top - 10, 8, 7, Math.sin(time * 1.4 + x) > 0 ? colors.router : colors.line);
    },
  },
  shop: {
    windows: "wide",
    base: "awning",
    roof: (g, x, w, top) => {
      const m = x + w / 2;
      g.moveTo(m, top);
      g.quadraticCurveTo(m - 9, top - 17, m, top - 34);
      g.quadraticCurveTo(m + 9, top - 17, m, top);
      path(g, m, top - 4, m, top - 30);
    },
  },
  server: {
    windows: "rows",
    roof: (g, x, w, top, _, colors, time) => {
      const m = x + w / 2;
      path(g, m, top, m, top - 32);
      path(g, m - 7, top - 10, m + 7, top - 10);
      path(g, m - 4, top - 19, m + 4, top - 19);
      if (Math.sin(time * 3 + x) > 0) fill(g, m - 2, top - 36, 4, 4, colors.router);
    },
  },
  lab: {
    parts: [[0, 0, 0.7], [0.16, 0.7, 1]],
    windows: "wide",
    roof: (g, x, w, top) => {
      const m = x + w / 2 + 3;
      const y = top - 17;
      path(g, m - 3, top, m - 3, top - 9);
      arc(g, m, y, 11, 0.15 * Math.PI, 1.15 * Math.PI);
      g.closePath();
      path(g, m, y, m + 7, y - 11);
    },
  },
  factory: {
    windows: "rows",
    roof: (g, x, w, top) => {
      for (const part of [0.14, 0.42, 0.7]) {
        const m = x + w * part;
        path(g, m, top, m + 2, top - 20, m + 9, top - 20, m + 11, top);
        path(g, m + 1, top - 13, m + 10, top - 13);
      }
    },
  },
  observatory: {
    parts: [[0, 0, 0.62], [0.12, 0.62, 1]],
    windows: "wide",
    roof: (g, x, w, top) => {
      const m = x + w / 2;
      const r = w * 0.34;
      arc(g, m, top, r, Math.PI);
      path(g, m + 3, top - r * 0.7, m + 17, top - r - 11, m + 22, top - r - 6, m + 8, top - r * 0.45);
    },
  },
  library: {
    windows: "tall",
    base: "steps",
    roof: (g, x, w, top) => {
      pediment(g, x, w, top);
      const m = x + w / 2;
      path(g, m, top - 23, m - 10, top - 28, m - 10, top - 36, m, top - 31, m + 10, top - 36, m + 10, top - 28, m, top - 23, m, top - 31);
    },
  },
  school: {
    windows: "wide",
    roof: (g, x, w, top) => {
      const m = x + w / 2;
      path(g, x - 3, top, m, top - 14, x + w + 3, top);
      path(g, m, top - 14, m, top - 36, m + 15, top - 31, m, top - 26);
    },
  },
  bank: {
    windows: "tall",
    base: "steps",
    roof: (g, x, w, top) => {
      pediment(g, x, w, top);
      arc(g, x + w / 2, top - 7, 4);
      path(g, x + w / 2, top - 19, x + w / 2, top - 25);
      arc(g, x + w / 2, top - 31, 6);
    },
  },
  clock: {
    parts: [[0, 0, 0.66], [0.17, 0.66, 1]],
    windows: "tall",
    roof: (g, x, w, top) => {
      const m = x + w / 2;
      arc(g, m, top - 11, 10);
      path(g, m, top - 17, m, top - 11, m + 4, top - 9);
      path(g, m - 7, top - 18, m, top - 32, m + 7, top - 18);
    },
  },
  exchange: {
    windows: "wide",
    roof: (g, x, w, top) => {
      const bar = (w - 8) / 4;
      for (let i = 0; i < 4; i++) g.rect(x + 5 + i * bar, top - 6 - i * 7, bar - 3, 6 + i * 7);
    },
  },
  bakery: {
    windows: "tall",
    base: "awning",
    roof: (g, x, w, top, _, colors, time) => {
      path(g, x - 3, top, x + w * 0.4, top - 15, x + w + 3, top);
      g.rect(x + w * 0.68, top - 20, 8, 15);
      for (let i = 0; i < 3; i++) {
        const part = (time * 0.25 + i / 3) % 1;
        fill(g, x + w * 0.68 + 2 + Math.sin(part * 5) * 3, top - 24 - part * 18, 3, 3, colors.muted);
      }
    },
  },
  restaurant: {
    windows: "wide",
    base: "awning",
    roof: (g, x, w, top) => {
      const m = x + w / 2;
      arc(g, m, top - 5, 14, Math.PI);
      path(g, m - 18, top - 5, m + 18, top - 5);
      arc(g, m, top - 22, 3);
    },
  },
  stalls: {
    parts: [[0, 0, 0.5], [0.1, 0.5, 1]],
    windows: "rows",
    base: "awning",
    roof: (g, x, w, top) => {
      path(g, x + 6, top, x + 6, top - 18, x + w / 2, top - 11, x + w - 6, top - 18, x + w - 6, top);
      for (const part of [0.3, 0.5, 0.7]) path(g, x + w * part - 4, top - 13, x + w * part, top - 5, x + w * part + 4, top - 13);
    },
  },
  hall: {
    parts: [[0, 0, 0.72], [0.12, 0.72, 0.9], [0.26, 0.9, 1]],
    windows: "tall",
    roof: (g, x, w, top) => path(g, x + w / 2 - 7, top, x + w / 2, top - 26, x + w / 2 + 7, top),
  },
  house: {
    windows: "wide",
    roof: (g, x, w, top) => {
      const m = x + w / 2;
      g.rect(m - 8, top - 17, 16, 10);
      path(g, m - 9, top - 17, m, top - 24, m + 9, top - 17);
      path(g, m - 6, top - 7, m - 6, top);
      path(g, m + 6, top - 7, m + 6, top);
    },
  },
};
/** For the test: each building of a district has a shape. */
export const SHAPE_NAMES = Object.keys(SHAPES);

type Walls = { shape: Shape; parts: [number, number, number][]; x: number; width: number; height: number; tokens: number };

/** One window is 8 tokens, and one row is 24 tokens. They light from the ground up. */
function walls(g: G, { shape, parts, x, width, height, tokens }: Walls, color: string, colors: Palette) {
  let lit = tokens / (shape.windows === "rows" ? 24 : 8);
  g.strokeStyle = color;
  for (const [margin, from, to] of parts) {
    const left = x + width * margin;
    const w = width * (1 - 2 * margin);
    const bottom = GROUND - height * from;
    const top = GROUND - height * to;
    fill(g, left, top, w, bottom - top, colors.surface);
    if (shape.windows === "rows") {
      for (let y = bottom - 10; y > top + 4; y -= 10, lit--) {
        fill(g, left + 6, y, w - 12, 4, colors.line);
        if (lit > 0) fill(g, left + 6, y, (w - 12) * Math.min(1, lit) * (0.6 + 0.4 * noise(y)), 4, color);
      }
    } else {
      const tall = shape.windows === "tall";
      const [step, wide, high] = tall ? [9, 4, 9] : [12, 7, 6];
      const columns = Math.max(1, Math.floor((w - 10 + step - wide) / step));
      const side = (w - (columns * step - step + wide)) / 2;
      for (let y = bottom - 14; y > top + 3; y -= 13)
        for (let i = 0; i < columns; i++, lit--) fill(g, left + side + i * step, y, wide, high, lit > 0 ? color : colors.line);
    }
    g.strokeRect(left, top, w, bottom - top);
  }
  if (shape.base === "steps") {
    fill(g, x - 4, GROUND - 5, width + 8, 5, colors.surface);
    g.strokeRect(x - 4, GROUND - 5, width + 8, 5);
  } else if (shape.base === "awning") {
    const stripes = Math.round(width / 8);
    const w = (width + 8) / stripes;
    for (let i = 0; i < stripes; i++) fill(g, x - 4 + i * w, GROUND - 22, w, 8, i % 2 ? colors.surface : color);
    fill(g, x + width / 2 - 6, GROUND - 13, 12, 13, colors.bg);
    g.strokeRect(x + width / 2 - 6, GROUND - 13, 12, 13);
  }
}

function crane(g: G, x: number, top: number, works: boolean, color: string, colors: Palette, time: number) {
  const y = top - 32;
  const hook = x - 20 + (works ? Math.sin(time * 1.8) * 9 : 0);
  g.strokeStyle = works ? colors.router : colors.muted;
  g.lineWidth = 1.4;
  g.beginPath();
  path(g, x, top, x, y - 8, x - 34, y, x + 12, y, x, y - 8);
  path(g, hook, y, hook, y + 15);
  g.stroke();
  fill(g, hook - 4, y + 15, 8, 5, works ? color : colors.muted);
}

function drawBuilding(g: G, view: View, scene: Scene, colors: Palette) {
  const { building, shown } = view;
  const camera = scene.city.camera ?? 0;
  const shape = SHAPES[building.kind] ?? SHAPES.house!;
  let x = view.x - camera;
  if (x > scene.width + 200 || x < -260) return;
  if (!view.open || shown.length === 0) {
    g.strokeStyle = colors.router;
    g.lineWidth = 1.6;
    g.setLineDash([4, 5]);
    g.strokeRect(x, GROUND - 46, towerWidth(0) * view.grow, 46);
    g.setLineDash([]);
    return;
  }
  for (let i = 0; i < shown.length - 1; i++) x -= towerWidth(shown[i]!.tokens) + PAIR;
  shown.forEach(({ seconds, tokens }, i) => {
    const target = building.towers[i]?.target ?? "local";
    const color = colors[target];
    const width = towerWidth(tokens);
    const height = towerHeight(seconds);
    const top = GROUND - height;
    const last = i === shown.length - 1;
    const finished = last && building.complete && !view.running;
    g.lineWidth = scene.hover === building.id ? 3 : 1.6;
    // The parts of a tower show only when it is complete, because its final height is not known before.
    walls(g, { shape, parts: (finished && shape.parts) || WHOLE, x, width, height, tokens }, color, colors);
    if (finished) {
      g.lineWidth = 1.6;
      g.strokeStyle = color;
      g.beginPath();
      shape.roof(g, x, width, top, color, colors, scene.time);
      g.stroke();
    } else if (last) {
      if (!view.running) {
        g.strokeStyle = colors.muted;
        g.setLineDash([4, 5]);
        g.strokeRect(x + 3, top - 40, width - 6, 40);
        g.setLineDash([]);
      }
      crane(g, x + width - 9, top, view.running, color, colors, scene.time);
    } else {
      // A lost answer: the top is broken.
      fill(g, x - 2, top - 2, width + 4, 5, colors.bg);
      g.beginPath();
      path(g, ...Array.from({ length: 7 }, (_, n) => [x + (width * n) / 6, top + (n % 2 ? -7 : 3)]).flat());
      g.stroke();
    }
    x += width + PAIR;
  });
}

const PROPS: Record<keyof typeof DISTRICTS, (g: G, x: number, s: number) => void> = {
  beach: (g, x, s) => {
    g.moveTo(x, GROUND);
    g.quadraticCurveTo(x + 2 * s, GROUND - 26 * s, x + 7 * s, GROUND - 46 * s);
    for (const [end, high] of [[-15, 36], [-12, 52], [2, 60], [19, 54], [24, 38]] as const) {
      g.moveTo(x + 7 * s, GROUND - 46 * s);
      g.quadraticCurveTo(x + ((7 + end) / 2) * s, GROUND - 58 * s, x + end * s, GROUND - high * s);
    }
  },
  tech: (g, x, s) => {
    path(g, x - 7 * s, GROUND, x, GROUND - 48 * s, x + 7 * s, GROUND);
    for (const [half, high] of [[5, 14], [3, 28], [8, 40]] as const)
      path(g, x - half * s, GROUND - high * s, x + half * s, GROUND - high * s);
  },
  campus: (g, x, s) => {
    path(g, x, GROUND, x, GROUND - 34 * s);
    path(g, x, GROUND - 26 * s, x + 5 * s, GROUND - 31 * s);
    arc(g, x, GROUND - 32 * s, 12 * s);
  },
  food: (g, x, s) => {
    path(g, x - 13 * s, GROUND, x - 13 * s, GROUND - 24 * s);
    path(g, x + 13 * s, GROUND, x + 13 * s, GROUND - 24 * s);
    path(g, x - 13 * s, GROUND - 10 * s, x + 13 * s, GROUND - 10 * s);
    path(g, ...[-16, 24, -11, 34, 11, 34, 16, 24, -16, 24].map((n, i) => (i % 2 ? GROUND - n * s : x + n * s)));
  },
  finance: (g, x, s) => lamp(g, x, s),
  town: (g, x, s) => lamp(g, x, s),
};
const lamp = (g: G, x: number, s: number) => {
  path(g, x, GROUND, x, GROUND - 40 * s);
  path(g, x - 7 * s, GROUND - 34 * s, x - 7 * s, GROUND - 40 * s, x + 7 * s, GROUND - 40 * s, x + 7 * s, GROUND - 34 * s);
};

function sky(g: G, scene: Scene) {
  const { width, top, time, dark, closed } = scene;
  const cloud = scene.models.filter((target) => target !== "local");
  const strip = scene.scale < 0.6;
  for (let i = 0; i < 90 * scene.night; i++)
    if (noise(i + Math.floor(time / 2 + noise(i) * 3)) > 0.2)
      fill(g, noise(i * 3) * width, top + noise(i * 5) * (strip ? 200 : 330), 1.6, 1.6, COLOR.muted);
  // The disc is the cloud. Each model has its stripes, and they are dark while the model is not available.
  const r = strip ? 60 : 78;
  const x = width - r - 60;
  // Below the buttons of the header, which end at 80 px.
  const y = top + (strip ? 90 : Math.max(175, 80 / scene.scale + r + 14));
  g.save();
  g.beginPath();
  g.arc(x, y, r, 0, 7);
  g.clip();
  fill(g, x - r, y - r, 2 * r, 2 * r, COLOR.bg);
  for (let i = 0; i < 10 && cloud.length; i++) {
    const target = cloud[i % cloud.length]!;
    g.globalAlpha = closed.includes(target) ? 0.18 : 1 - dark * 0.82;
    const part = ((i * 16 + (dark > 0.5 ? 0 : time * 6)) % 160) / 160;
    fill(g, x - r, y - r + part * 2 * r, 2 * r, 2 + 10 * (1 - part), COLOR[target]);
  }
  g.restore();
  g.globalAlpha = 1 - dark * 0.5;
  g.strokeStyle = COLOR.muted;
  g.lineWidth = 1.6;
  if (dark > 0.5) g.setLineDash([3, 7]);
  g.beginPath();
  g.arc(x, y, r + 8, 0, 7);
  g.stroke();
  g.setLineDash([]);
  g.globalAlpha = 1;
  return { x, y: y + r };
}

function tracks(g: G, scene: Scene, bright: (lot: Lot) => boolean) {
  const { width, city, scale, lost, closed, time } = scene;
  const models = SIZES.filter((target) => scene.models.includes(target)).reverse();
  const camera = city.camera ?? 0;
  const stop = signalX(width);
  const words = scale >= 0.6;
  const size = 15 / scale;
  const label = (text: string, x: number, y: number, color: string) => {
    g.font = `700 ${size}px ${scene.font}`;
    fill(g, x - 6, y - size, g.measureText(text).width + 12, size * 1.45, COLOR.bg);
    g.fillStyle = color;
    g.fillText(text, x, y);
  };
  fill(g, 0, GROUND, width, 400, COLOR.bg);
  fill(g, 0, GROUND, width, 3, COLOR.router);
  for (let x = -(((camera % 58) + 58) % 58); x < width; x += 58) fill(g, x, TRACK.local, 3, 400, COLOR.line);

  g.lineWidth = 2.5;
  for (const target of models) {
    g.strokeStyle = (closed.includes(target) ? DARK : COLOR)[target];
    if (closed.includes(target)) g.setLineDash([6, 9]);
    g.beginPath();
    path(g, stop, TRUNK, stop + 34, TRACK[target], width, TRACK[target]);
    g.stroke();
    g.setLineDash([]);
  }
  fill(g, 0, TRUNK - 1, stop, 2.5, COLOR.router);

  if (words) {
    for (const lot of city.lots) {
      const x = lot.x - camera;
      if (x > width || x + lot.width < 0) continue;
      const name = DISTRICTS[lot.district].name;
      fill(g, x, SIGN.top, lot.width, SIGN.height, COLOR.bg);
      g.strokeStyle = bright(lot) ? COLOR.router : COLOR.line;
      g.lineWidth = 2;
      g.strokeRect(x, SIGN.top, lot.width, SIGN.height);
      g.font = `700 ${size}px ${scene.font}`;
      const long = g.measureText(name).width;
      // The name stays in sight when the start of the district is not.
      const left = Math.min(Math.max(x, 0) + 12, x + lot.width - long - 10);
      g.fillStyle = bright(lot) ? COLOR.router : COLOR.muted;
      if (lot.width > long + 18) g.fillText(name, left, SIGN.top + SIGN.height / 2 + size * 0.35);
    }
    if (lost) {
      const text = `Cloud line closed${scene.retry > 0 ? `. Next try in ${Math.ceil(scene.retry)} s` : ""}`;
      g.font = `700 ${size}px ${scene.font}`;
      label(text, Math.max(stop + 50, width - g.measureText(text).width - 24), TRACK.medium + size * 0.35, COLOR.text);
    }
  }

  // The signal is the router.
  const train = city.train;
  const high = 4 + 19 * models.length;
  const top = GROUND - 60 - high;
  fill(g, stop - 15, top + high - 2, 3, TRUNK - top - high + 2, COLOR.muted);
  fill(g, stop - 26, top, 25, high, COLOR.bg);
  g.strokeStyle = COLOR.muted;
  g.lineWidth = 1.6;
  g.strokeRect(stop - 26, top, 25, high);
  models.forEach((target, i) => {
    const waits = train && !train.target && Math.floor(time * 6) % models.length === i;
    g.beginPath();
    g.arc(stop - 13.5, top + 11.5 + i * 19, 6.5, 0, 7);
    g.fillStyle = train?.target === target ? COLOR[target] : waits ? COLOR.router : COLOR.line;
    g.fill();
  });
  if (!train) return;
  if (words) {
    const text = train.target ? LABEL[train.target] : "Router";
    label(text, stop + 8, GROUND - 76, COLOR[train.target ?? "router"]);
  }
  for (let car = 0; car < 3; car++) {
    const x = train.x - car * 33 - 30;
    const part = train.target ? Math.max(0, Math.min(1, (x + 15 - stop) / 34)) : 0;
    const y = TRUNK + ((train.target ? TRACK[train.target] : TRUNK) - TRUNK) * part - 14;
    fill(g, x, y, 30, 13, COLOR.router);
    for (let i = 0; i < 3; i++) fill(g, x + 4 + i * 9, y + 3, 5, 4, COLOR.bg);
  }
}

/** Tokens come from the disc for a cloud model, and from the ground for the local model. */
function tokens(g: G, scene: Scene, disc: { x: number; y: number }) {
  for (const view of scene.city.views.values()) {
    const tower = view.shown.at(-1);
    if (!view.running || !view.open || !tower) continue;
    const x = view.x - (scene.city.camera ?? 0);
    const roof = GROUND - towerHeight(tower.seconds) - 6;
    const middle = x + towerWidth(tower.tokens) / 2;
    if (view.building.towers.at(-1)?.target !== "local") {
      for (let i = 0; i < 9; i++) {
        const part = (scene.time * 0.8 + i / 9) % 1;
        const from = disc.y + 16;
        fill(g, disc.x + (middle - disc.x) * part - 3, from + (roof - from) * part, 5, 7 + (i % 2) * 4, COLOR.router);
      }
    } else {
      for (let i = 0; i < 4; i++) {
        const part = (scene.time * 0.5 + i / 4) % 1;
        fill(g, x - 10, GROUND - 8 - (GROUND - roof) * part * 0.95, 5, 7, COLOR.router);
      }
    }
  }
}

export function draw(g: G, scene: Scene) {
  const { width, top, city, chat, strike } = scene;
  const camera = city.camera ?? 0;
  g.lineJoin = "round";
  g.textAlign = "left";
  g.setLineDash([]);
  fill(g, 0, top, width, HEIGHT + 400, COLOR.bg);
  const disc = sky(g, scene);

  scene.far.forEach((layer, i) => {
    const tall = (layer.height / layer.width) * PERIOD;
    const offset = (((camera * (i ? 0.3 : 0.12)) % PERIOD) + PERIOD) % PERIOD;
    for (let x = -offset; x < width; x += PERIOD) g.drawImage(layer, x, GROUND - tall, PERIOD, tall);
  });

  const views = [...city.views.values()];
  const open = views.some((view) => view.building.chat === chat);
  const inside = (lot: Lot) => views.filter((view) => view.building.district === lot.district);
  const bright = (list: View[]) => !open || list.some((view) => view.building.chat === chat);
  for (const lot of city.lots) {
    const own = inside(lot);
    const grow = Math.max(...own.map((view) => view.grow));
    g.strokeStyle = bright(own) ? COLOR.muted : DARK.muted;
    g.lineWidth = 1.6;
    g.beginPath();
    PROPS[lot.district](g, lot.x - camera + 20 * grow, grow);
    PROPS[lot.district](g, lot.x - camera + lot.width - 14 * grow, grow * 0.8);
    g.stroke();
  }
  for (const view of views) drawBuilding(g, view, scene, bright([view]) ? COLOR : DARK);
  tokens(g, scene, disc);
  tracks(g, scene, (lot) => bright(inside(lot)));

  // One strike when the connection fails.
  if (strike !== undefined && strike < 0.7 && !(strike > 0.16 && strike < 0.26)) {
    g.strokeStyle = COLOR.strike;
    g.lineWidth = 3;
    g.beginPath();
    let x = disc.x;
    let y = disc.y - 40;
    g.moveTo(x, y);
    const step = (GROUND - y) / 8;
    for (let i = 1; i <= 8; i++) {
      x += (noise(i * 3.7 + Math.floor(strike * 9)) - 0.5) * 64;
      y += step;
      g.lineTo(x, y);
    }
    g.stroke();
  }
}

/** The text for the building at the pointer. */
export function describe({ query, kind, towers, complete }: View["building"], shown: View["shown"]): string {
  const models = towers.map(({ target }) => target).join(", then ");
  const sum = (key: "seconds" | "tokens") => shown.reduce((total, tower) => total + tower[key], 0);
  const end = complete ? "" : ", not complete";
  return `${query} (${BUILDING_NAME[kind] ?? "Building"}: ${models}, ${sum("seconds").toFixed(1)} s, ${Math.round(sum("tokens"))} tokens${end})`;
}
