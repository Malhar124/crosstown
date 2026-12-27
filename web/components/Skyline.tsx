"use client";

import { useEffect, useRef } from "react";
import type { RequestRow } from "@/lib/gateway";
import { City, draw, HEIGHT } from "@/lib/skyline";

type Props = { requests: RequestRow[]; streaming: boolean; lost: boolean };

export function Skyline({ requests, streaming, lost }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const live = useRef({ requests, streaming, lost });
  const redraw = useRef(() => {});

  useEffect(() => {
    live.current = { requests, streaming, lost };
    redraw.current();
  }, [requests, streaming, lost]);

  useEffect(() => {
    const element = canvas.current;
    const g = element?.getContext("2d");
    if (!element || !g) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const city = new City();
    let rows: RequestRow[] | undefined;
    let time = 0;
    let dark = live.current.lost ? 1 : 0;
    let wasLost = live.current.lost;
    let struckAt: number | undefined;
    let last = 0;
    let frame = 0;

    const paint = () => {
      const now = live.current;
      const still = reduced.matches;
      if (rows !== now.requests) {
        rows = now.requests;
        city.update(rows);
        if (still) city.reset();
      }
      if (now.lost && !wasLost) struckAt = time;
      wasLost = now.lost;
      const goal = now.lost ? 1 : 0;
      dark = still || Math.abs(goal - dark) < 0.002 ? goal : dark + (goal - dark) * 0.09;
      if (element.height === 0) return;
      const scale = element.height / HEIGHT;
      g.setTransform(scale, 0, 0, scale, 0, 0);
      draw(g, element.width / scale, scale / devicePixelRatio, city, {
        time,
        dark,
        falling: now.streaming && !now.lost,
        strike: still || struckAt === undefined ? undefined : time - struckAt,
        still,
      });
    };
    const loop = (now: number) => {
      frame = requestAnimationFrame(loop);
      if (now - last < 32) return; // 30 frames each second
      time += Math.min(now - last, 66) / 1000;
      last = now;
      paint();
    };
    const start = () => {
      cancelAnimationFrame(frame);
      city.reset();
      paint();
      if (!reduced.matches) frame = requestAnimationFrame(loop);
    };
    const size = new ResizeObserver(() => {
      element.width = Math.round(element.clientWidth * devicePixelRatio);
      element.height = Math.round(element.clientHeight * devicePixelRatio);
      city.reset();
      paint();
    });

    redraw.current = () => reduced.matches && paint();
    size.observe(element);
    reduced.addEventListener("change", start);
    start();
    return () => {
      cancelAnimationFrame(frame);
      size.disconnect();
      reduced.removeEventListener("change", start);
      redraw.current = () => {};
    };
  }, []);

  return (
    <div className="skyline">
      <canvas ref={canvas} role="img" aria-label="A flat skyline. Each building is one request." />
      <p className="legend">
        Each building is one request. <span className="cloud">Red is cloud</span>,{" "}
        <span className="local">green is local</span>.
      </p>
    </div>
  );
}
