"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { describe, draw, drawFar, frame, GROUND, SIGN } from "@/lib/draw";
import { LABEL, type RequestRow, type Target } from "@/lib/gateway";
import { type Building, City, type District, DISTRICTS, isDistrict, night } from "@/lib/skyline";
import { DistrictChats } from "./DistrictChats";

type Props = {
  requests: RequestRow[];
  /** The open chat. Its buildings are bright. */
  chat: string;
  /** The building of the newest answer in the open chat. */
  live?: Building;
  /** An answer runs. */
  asking: boolean;
  /** The models that are set up, and the ones of them that are not available. */
  models: Target[];
  closed: Target[];
  /** No cloud model is available. */
  lost: boolean;
  /** Seconds until the next try of a cloud model. */
  retry: number;
};

/** The camera stays where it was when another chat opens. */
let lastCamera: number | undefined;

export function Skyline(props: Props) {
  const router = useRouter();
  const canvas = useRef<HTMLCanvasElement>(null);
  const tip = useRef<HTMLParagraphElement>(null);
  const latest = useRef(props);
  const changed = useRef(() => {});
  const goTo = useRef((_: District) => {});
  const [open, setOpen] = useState<District>();
  const { requests, chat, live, asking, models, closed, lost, retry } = props;

  /** The name of a district shows its chats. The same name again, or an empty place, closes the list. */
  const select = useCallback((district?: District) => {
    setOpen((now) => (now === district ? undefined : district));
    if (district) goTo.current(district);
  }, []);

  useEffect(() => {
    latest.current = { requests, chat, live, asking, models, closed, lost, retry };
    changed.current();
  }, [requests, chat, live, asking, models, closed, lost, retry]);

  useEffect(() => {
    const element = canvas.current;
    const g = element?.getContext("2d");
    const note = tip.current;
    if (!element || !g || !note) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const font = getComputedStyle(element).fontFamily;
    const city = new City();
    city.camera = lastCamera;
    let view = frame(element.clientWidth, element.clientHeight);
    let far: HTMLCanvasElement[] = [];
    let farKey = "";
    let hover: string | undefined;
    let time = 0;
    let dark = latest.current.lost ? 1 : 0;
    let wasLost = latest.current.lost;
    let struckAt: number | undefined;
    let retryAt = 0;
    let lastRetry = 0;
    let last = 0;
    let request = 0;

    const update = () => {
      const now = latest.current;
      city.update(now.requests, now.live, now.asking);
      if (now.lost && !wasLost) struckAt = time;
      wasLost = now.lost;
      if (now.retry !== lastRetry) {
        lastRetry = now.retry;
        retryAt = performance.now() + now.retry * 1000;
      }
    };
    const paint = () => {
      // The page can hide the city before the canvas has its new size.
      if (element.width === 0 || element.height === 0 || element.clientHeight === 0) return;
      const now = latest.current;
      const pixels = element.height / element.clientHeight;
      const date = new Date();
      // The lights of the far city change in steps, so that the layers are drawn again only a few times.
      const light = Math.round(night(date.getHours() + date.getMinutes() / 60) * 8) / 8;
      const key = `${view.scale * pixels} ${light}`;
      if (key !== farKey) {
        far = drawFar(view.scale * pixels, light);
        farKey = key;
      }
      g.setTransform(view.scale * pixels, 0, 0, view.scale * pixels, 0, -view.top * view.scale * pixels);
      draw(g, {
        ...view,
        city,
        time,
        dark,
        night: light,
        models: now.models,
        closed: now.closed,
        lost: now.lost,
        retry: Math.max(0, (retryAt - performance.now()) / 1000),
        strike: reduced.matches || struckAt === undefined ? undefined : time - struckAt,
        chat: now.chat,
        hover,
        font,
        far,
      });
    };
    const still = () => {
      dark = latest.current.lost ? 1 : 0;
      city.settle(view.width, latest.current.chat);
      paint();
    };
    const loop = (now: number) => {
      request = requestAnimationFrame(loop);
      if (now - last < 32) return; // 30 frames each second
      const seconds = Math.min(now - last, 66) / 1000;
      last = now;
      time += seconds;
      const goal = latest.current.lost ? 1 : 0;
      dark = Math.abs(goal - dark) < 0.002 ? goal : dark + (goal - dark) * 0.09;
      city.step(seconds, view.width, latest.current.chat);
      lastCamera = city.camera;
      paint();
    };
    const start = () => {
      cancelAnimationFrame(request);
      if (reduced.matches) still();
      else request = requestAnimationFrame(loop);
    };
    const resize = () => {
      element.width = Math.round(element.clientWidth * devicePixelRatio);
      element.height = Math.round(element.clientHeight * devicePixelRatio);
      if (element.height === 0) return;
      const { width } = view;
      view = frame(element.clientWidth, element.clientHeight);
      city.resize(width, view.width, latest.current.chat);
      if (reduced.matches) still();
      else paint();
    };
    const size = new ResizeObserver(resize);

    const find = ({ offsetX, offsetY }: MouseEvent) => {
      const x = offsetX / view.scale;
      const y = offsetY / view.scale + view.top;
      const place = x + (city.camera ?? 0);
      const onSign = y >= SIGN.top && y <= SIGN.top + SIGN.height;
      return {
        building: city.at(x, GROUND - y),
        lot: onSign ? city.lots.find((lot) => place >= lot.x && place <= lot.x + lot.width) : undefined,
      };
    };
    let grabbed: { x: number; moved: boolean } | undefined;
    const point = (event: PointerEvent) => {
      if (grabbed) {
        const distance = event.clientX - grabbed.x;
        if (grabbed.moved || Math.abs(distance) > 5) {
          grabbed = { x: event.clientX, moved: true };
          city.panBy(-distance / view.scale);
          if (reduced.matches) still();
        }
      }
      const { building, lot } = grabbed?.moved ? {} : find(event);
      const shown = building && city.views.get(building.id)?.shown;
      hover = building?.id;
      element.style.cursor = grabbed?.moved ? "grabbing" : building || lot ? "pointer" : "grab";
      note.hidden = !shown;
      if (building && shown) {
        note.textContent = describe(building, shown);
        const left = Math.max(8, Math.min(event.offsetX + 14, element.clientWidth - note.offsetWidth - 8));
        const top = Math.max(8, event.offsetY - note.offsetHeight - 14);
        note.style.transform = `translate(${left}px, ${top}px)`;
      }
      if (reduced.matches) paint();
    };
    const grab = (event: PointerEvent) => {
      if (event.button !== 0) return;
      grabbed = { x: event.clientX, moved: false };
      element.setPointerCapture(event.pointerId);
    };
    const release = (event: PointerEvent) => {
      const moved = grabbed?.moved;
      grabbed = undefined;
      if (moved || moved === undefined || event.type === "pointercancel") return;
      const { building, lot } = find(event);
      if (building && building.chat !== latest.current.chat) router.push(`/c/${building.chat}`);
      else select(lot?.district);
    };
    const leave = () => {
      hover = undefined;
      note.hidden = true;
      if (reduced.matches) paint();
    };
    const wheel = (event: WheelEvent) => {
      if (Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return;
      event.preventDefault(); // a sideways swipe must not open the previous page
      city.panBy(event.deltaX / view.scale);
      if (reduced.matches) still();
    };
    element.addEventListener("pointermove", point);
    element.addEventListener("pointerdown", grab);
    element.addEventListener("pointerup", release);
    element.addEventListener("pointercancel", release);
    element.addEventListener("pointerleave", leave);
    element.addEventListener("wheel", wheel, { passive: false });

    goTo.current = (district) => {
      const lot = city.lots.find((lot) => lot.district === district);
      if (!lot) return;
      city.panTo(lot.x + lot.width / 2 - view.width / 2);
      if (reduced.matches) still();
    };
    changed.current = () => {
      update();
      if (reduced.matches) still();
    };
    update();
    resize();
    size.observe(element);
    reduced.addEventListener("change", start);
    start();
    return () => {
      cancelAnimationFrame(request);
      size.disconnect();
      reduced.removeEventListener("change", start);
      element.removeEventListener("pointermove", point);
      element.removeEventListener("pointerdown", grab);
      element.removeEventListener("pointerup", release);
      element.removeEventListener("pointercancel", release);
      element.removeEventListener("pointerleave", leave);
      element.removeEventListener("wheel", wheel);
      changed.current = () => {};
    };
  }, [router, select]);

  const used = new Set(requests.filter((row) => row.query).map((row) => (isDistrict(row.district) ? row.district : "town")));
  const districts = (Object.keys(DISTRICTS) as District[]).filter((district) => used.has(district));
  return (
    <aside className="skyline" aria-label="City">
      <canvas
        ref={canvas}
        role="img"
        aria-label="A flat city. Each building is one question, and each district is one subject. The History page has the same chats as a list."
      />
      <p ref={tip} className="tip" hidden />
      {open && <DistrictChats key={open} district={open} chat={chat} onClose={() => setOpen(undefined)} />}
      <div className="legend">
        <p>
          The color is the model:{" "}
          {models.map((target, i) => (
            <span key={target} className={target}>
              {i > 0 && ", "}
              {LABEL[target].toLowerCase()}
            </span>
          ))}
          . The height is the time, and the light is the tokens.
        </p>
        {districts.length > 0 && (
          <nav aria-label="Chats of each district">
            {districts.map((district) => (
              <button
                key={district}
                type="button"
                className="action"
                aria-expanded={open === district}
                onClick={() => select(district)}
              >
                {DISTRICTS[district].name}
              </button>
            ))}
          </nav>
        )}
      </div>
    </aside>
  );
}
