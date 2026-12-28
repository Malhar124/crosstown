import { type KeyboardEvent, type PointerEvent, type RefObject, useEffect, useRef } from "react";

const STEP = 32;

/** The width stays when another chat opens. The cookie is for a new visit: the server needs it for the first picture. */
let lastWidth: string | undefined;
export const panelWidth = (saved?: string) => lastWidth ?? saved;

type Props = {
  panel: RefObject<HTMLElement | null>;
  /** Marks the place of the reader. The result goes back to it after a change of the width. */
  hold: () => () => void;
};

/** The line between the chat and the city. The style sheet has the limits of the width. */
export function Divider({ panel, hold }: Props) {
  const line = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; width: number; goBack: () => void }>(undefined);

  useEffect(() => {
    const box = panel.current;
    if (!box) return;
    const size = new ResizeObserver(() =>
      line.current?.setAttribute("aria-valuenow", String(Math.round((100 * box.offsetWidth) / innerWidth))),
    );
    size.observe(box);
    return () => size.disconnect();
  }, [panel]);

  // Directly, without a new render: a render reads all the answers again for each move of the pointer.
  const resize = (width: number) => panel.current?.parentElement?.style.setProperty("--panel", `${Math.round(width)}px`);
  const save = () => {
    const width = panel.current?.offsetWidth;
    if (!width) return;
    resize(width);
    lastWidth = `${width}px`;
    document.cookie = `panel=${width}; path=/; max-age=31536000; samesite=lax`;
  };
  const grab = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || drag.current || !panel.current) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { x: event.clientX, width: panel.current.offsetWidth, goBack: hold() };
  };
  const move = (event: PointerEvent) => {
    if (!drag.current) return;
    resize(drag.current.width + event.clientX - drag.current.x);
    drag.current.goBack();
  };
  const release = () => {
    if (!drag.current) return;
    drag.current = undefined;
    save();
  };
  const press = (event: KeyboardEvent) => {
    const now = panel.current?.offsetWidth ?? 0;
    const keys: Record<string, number> = { ArrowLeft: now - STEP, ArrowRight: now + STEP, Home: 0, End: innerWidth };
    const width = keys[event.key];
    if (width === undefined) return;
    event.preventDefault();
    const goBack = hold();
    resize(width);
    goBack();
    save();
  };

  return (
    <div
      ref={line}
      className="divider"
      role="separator"
      aria-orientation="vertical"
      aria-label="Width of the chat"
      aria-valuenow={40}
      tabIndex={0}
      // A click must not take the focus away from the question field.
      onMouseDown={(event) => event.preventDefault()}
      onPointerDown={grab}
      onPointerMove={move}
      onLostPointerCapture={release}
      onKeyDown={press}
    />
  );
}
