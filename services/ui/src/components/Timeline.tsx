import { useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react";
import { day } from "../lib/format";
import { inYear, newMayors, tenures, timeOf, useMayors, type Tenure } from "../lib/mayors";
import type { Selection } from "./Filters";

/** Space after the last year, so the name of a mayor elected in its November still fits. */
const AFTER = 1;

interface Props {
  sel: Selection;
  /** Whose mayors to show below the years; null = none pointed at yet, left out = no such row. */
  municipality?: { sifra: string; naziv: string } | null;
  /** Stay in view while the page scrolls. */
  sticky?: boolean;
}

/** The year slider. Local elections are pinned to their day. */
export function Timeline({ sel, municipality, sticky }: Props) {
  const data = useMayors();
  const rail = useRef<HTMLDivElement>(null);
  /** Where the handle is while it is dragged, on the time axis. */
  const [dragged, setDragged] = useState<number | null>(null);

  const known = (sel.years.data ?? []).map((y) => y.year);
  if (!sel.year || !known.length) return <div className="timeline" />;
  const year = sel.year;
  const first = Math.min(...known);
  const last = Math.max(...known);
  const span = last + 1 - first + AFTER;
  const left = (time: number) => `${((time - first) / span) * 100}%`;
  const place = (from: number, to: number): CSSProperties => ({
    left: left(from),
    width: `${((to - from) / span) * 100}%`,
  });

  const elections = (data?.elections ?? []).filter((e) => e.year >= first && e.year <= last);
  const election = elections.find((e) => e.year === year);

  const choose = (y: number) => {
    if (y !== year && known.includes(y)) sel.setYear(y);
  };
  const point = (e: PointerEvent) => {
    const box = rail.current!.getBoundingClientRect();
    const time = first + ((e.clientX - box.left) / box.width) * span;
    setDragged(Math.min(Math.max(time, first), last + 1));
    choose(Math.min(Math.max(Math.floor(time), first), last));
  };
  const onKeyDown = (e: KeyboardEvent) => {
    const earlier = known.filter((y) => y < year);
    const later = known.filter((y) => y > year);
    const target = {
      ArrowLeft: Math.max(...earlier),
      ArrowDown: Math.max(...earlier),
      ArrowRight: Math.min(...later),
      ArrowUp: Math.min(...later),
      Home: first,
      End: last,
    }[e.key];
    if (target === undefined) return;
    e.preventDefault();
    choose(target);
  };

  const all = municipality && data ? tenures(data.mayors[municipality.sifra] ?? []) : [];

  return (
    <div className={sticky ? "timeline sticky" : "timeline"}>
      <div
        ref={rail}
        className={dragged === null ? "slider" : "slider dragged"}
        role="slider"
        tabIndex={0}
        aria-label="Leto"
        aria-valuemin={first}
        aria-valuemax={last}
        aria-valuenow={year}
        aria-valuetext={election ? `${year}, leto lokalnih volitev` : `${year}`}
        onKeyDown={onKeyDown}
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          point(e);
        }}
        onPointerMove={(e) => dragged !== null && point(e)}
        onPointerUp={() => setDragged(null)}
        onPointerCancel={() => setDragged(null)}
      >
        {elections.map((e) => (
          <span
            key={e.year}
            className={e.year === year ? "pin on" : "pin"}
            style={{ left: left(timeOf(e.first)) }}
          >
            <span>
              volitve<i> {day(e.first).replace(/ \d{4}$/, "")}</i>
            </span>
          </span>
        ))}
        {Array.from({ length: last + 1 - first }, (_, i) => first + i).map((y) => (
          <span
            key={y}
            className={[
              "year",
              y === year && "on",
              elections.some((e) => e.year === y) && "election",
              !known.includes(y) && "empty",
            ]
              .filter(Boolean)
              .join(" ")}
            style={place(y, y + 1)}
          >
            <i>{Math.floor(y / 100)}</i>
            {String(y).slice(2)}
          </span>
        ))}
        <span className="handle" style={{ left: left(dragged ?? year + 0.5) }} />
      </div>

      {municipality !== undefined && data && (
        <div className={municipality ? "mayors" : "mayors none"}>
          <div className="blocks">
            {municipality ? (
              all.map((t) => (
                <Block key={t.elected[0]} tenure={t} year={year} {...{ first, last, place }} />
              ))
            ) : (
              <p>Pokažite na občino in tu se izpišejo njeni župani</p>
            )}
          </div>
          <p className="caption">
            {municipality ? (
              <>
                <b>{municipality.naziv}</b>, na čelu občine {year}: {namesIn(all, year)}
              </>
            ) : election ? (
              <>
                Lokalne volitve {day(election.first)}: nov župan v{" "}
                {newMayors(data.mayors, election)} od {Object.keys(data.mayors).length} občin
              </>
            ) : null}
          </p>
        </div>
      )}
    </div>
  );
}

function namesIn(all: Tenure[], year: number): string {
  return inYear(all, year)
    .map((t, i) => (i ? `od volitev ${day(t.elected[0])} ${t.name}` : t.name))
    .join(", ");
}

function Block({
  tenure,
  year,
  first,
  last,
  place,
}: {
  tenure: Tenure;
  year: number;
  first: number;
  last: number;
  place: (from: number, to: number) => CSSProperties;
}) {
  const end = last + 1 + AFTER;
  const from = Math.max(timeOf(tenure.elected[0]), first);
  const to = tenure.until ? timeOf(tenure.until) : end;
  if (to <= first) return null;
  const on = inYear([tenure], year).length > 0;
  return (
    <span
      className={["block", on && "on", !tenure.until && "open"].filter(Boolean).join(" ")}
      style={place(from, to)}
      title={`${tenure.name}, izvolitve: ${tenure.elected.map(day).join(", ")}`}
    >
      {tenure.elected
        .map(timeOf)
        .filter((t) => t > from)
        .map((t) => (
          <i key={t} style={{ left: `${((t - from) / (to - from)) * 100}%` }} />
        ))}
      <span>{tenure.name}</span>
    </span>
  );
}
