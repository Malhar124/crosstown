import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";

/** A long question shows its first lines, so that the answer is near. The children are its other buttons. */
export function Question({
  text,
  onLong,
  onToggle,
  children,
}: {
  text: string;
  /** The button is now there, so the chat is higher. */
  onLong: () => void;
  onToggle: () => void;
  children?: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [long, setLong] = useState(false);
  const [open, setOpen] = useState(false);

  // Only the browser knows the number of lines: it depends on the width and the font.
  useLayoutEffect(() => {
    const box = heading.current;
    if (open || !box) return;
    const measure = () => setLong(box.scrollHeight > box.clientHeight + 1);
    measure();
    void document.fonts.ready.then(measure);
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, [open, text]);

  useEffect(() => {
    if (long) onLong();
  }, [long, onLong]);

  const toggle = () => {
    // The end of an open question can be far below its start.
    if (open) heading.current?.scrollIntoView();
    setOpen(!open);
    onToggle();
  };

  return (
    <div className="turn">
      <h2 ref={heading} className={open ? "question" : "question short"}>
        {text}
      </h2>
      {(long || children) && (
        <div className="actions">
          {children}
          {long && (
            <button type="button" className="action" onClick={toggle}>
              {open ? "Show less" : "Show all"}
              <span className="sr"> of the question</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
