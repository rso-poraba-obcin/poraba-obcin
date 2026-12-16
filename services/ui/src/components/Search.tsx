import { useId, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { Municipality } from "../lib/api";
import { fold } from "../lib/format";

/** Find a municipality by name and open its profile (combobox with keyboard support). */
export function Search({ items }: { items: Municipality[] }) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const navigate = useNavigate();
  const { search } = useLocation();
  const id = useId();

  const q = fold(text);
  const hits = q
    ? items
        .map((m) => ({ m, at: fold(m.naziv).indexOf(q) }))
        .filter((h) => h.at >= 0)
        // Names starting with the text come first.
        .sort(
          (a, b) => Number(a.at > 0) - Number(b.at > 0) || a.m.naziv.localeCompare(b.m.naziv, "sl"),
        )
        .slice(0, 8)
        .map((h) => h.m)
    : [];
  const show = open && q !== "";
  const go = (m: Municipality) => navigate({ pathname: `/obcine/${m.sifra}`, search });

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") return setOpen(false);
    if (!show || !hits.length) return;
    if (e.key === "ArrowDown") setActive((active + 1) % hits.length);
    else if (e.key === "ArrowUp") setActive((active + hits.length - 1) % hits.length);
    else if (e.key === "Enter") go(hits[active]);
    else return;
    e.preventDefault();
  };

  return (
    <div className="field search">
      <label htmlFor={`${id}-input`}>Poišči občino</label>
      <input
        id={`${id}-input`}
        type="text"
        role="combobox"
        autoComplete="off"
        placeholder="Maribor"
        aria-expanded={show}
        aria-controls={`${id}-list`}
        aria-activedescendant={show && hits[active] ? `${id}-${active}` : undefined}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      {show && (
        <ul id={`${id}-list`} role="listbox">
          {hits.map((m, i) => (
            <li
              key={m.sifra}
              id={`${id}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseEnter={() => setActive(i)}
              // mousedown: blur would close the list before a click arrives
              onMouseDown={(e) => {
                e.preventDefault();
                go(m);
              }}
            >
              {m.naziv}
            </li>
          ))}
          {!hits.length && <li>Ni zadetkov</li>}
        </ul>
      )}
    </div>
  );
}
