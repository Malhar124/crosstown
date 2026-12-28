const PATHS = {
  plus: "M12 5v14M5 12h14",
  copy: "M9 9h11v11H9zM15 9V4H4v11h5",
  done: "M5 12l5 5L19 7",
  edit: "M4 20h4L20 8l-4-4L4 16z",
  again: "M19 12a7 7 0 1 1-2-5M19 3v5h-5",
  larger: "M12 20V5M6 11l6-6 6 6",
  delete: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  search: "M10.5 4a6.5 6.5 0 1 1 0 13a6.5 6.5 0 0 1 0-13zM15.5 15.5L21 21",
};

/** Only a help for the eye: the word beside it is the name, so a screen reader does not read the icon. */
export function Icon({ name }: { name: keyof typeof PATHS }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}
