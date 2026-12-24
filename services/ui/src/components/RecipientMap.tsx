import { memo, useState } from "react";
import { eurCompact, eurTick } from "../lib/format";
import { zoomTo, type Box, type MapGeometry, type Shape } from "../lib/geo";
import { readableName } from "../lib/names";
import { legendAmounts, radius, type Dot } from "../lib/places";
import { Tooltip } from "./ui";

const NAMED = 5;

const Base = memo(function Base({ map, home }: { map: MapGeometry; home: Shape }) {
  return (
    <>
      {map.shapes.map((s) => (
        <path key={s.sifra} d={s.d} className="land" />
      ))}
      <path d={home.d} className="land-home" />
    </>
  );
});

/** Dots where the recipients are registered. Lit dots stand out, the others fade. */
export function RecipientMap({
  map,
  home,
  dots,
  lit,
  zoomed,
  onPlace,
}: {
  map: MapGeometry;
  home: Shape;
  dots: Dot[];
  /** null = nothing is highlighted */
  lit: Set<Dot> | null;
  zoomed: boolean;
  onPlace: (dot: Dot | null) => void;
}) {
  const [pointed, setPointed] = useState<{ dot: Dot; x: number; y: number } | null>(null);
  const view: Box = zoomed ? zoomTo(home.box, map) : { x: 0, y: 0, ...map };
  // Dots and labels keep their size on the screen when the map is zoomed.
  const k = view.width / map.width;
  const largest = dots[0]?.place.amount ?? 0;

  const point = (e: React.MouseEvent) => {
    const i = (e.target as SVGElement).dataset.dot;
    const dot = i === undefined ? null : dots[Number(i)];
    setPointed(dot && { dot, x: e.clientX, y: e.clientY });
    if (dot !== (pointed?.dot ?? null)) onPlace(dot);
  };
  const leave = () => {
    setPointed(null);
    if (pointed) onPlace(null);
  };

  return (
    <div className="map">
      <svg
        viewBox={`${view.x} ${view.y} ${view.width} ${view.height}`}
        role="img"
        aria-label={`Zemljevid sedežev prejemnikov občine ${home.naziv}. Največji prejemniki so v tabeli ob zemljevidu.`}
        // A tap also sends pointer events, but should keep the tooltip open: that is onClick.
        onPointerMove={(e) => e.pointerType !== "touch" && point(e)}
        onPointerLeave={(e) => e.pointerType !== "touch" && leave()}
        onClick={point}
      >
        <Base map={map} home={home} />
        <g className={lit ? "dots faded" : "dots"}>
          {dots.map((d, i) => (
            <circle key={i} cx={d.x} cy={d.y} r={d.r * k} />
          ))}
        </g>
        {lit && (
          <g className="dots lit">
            {[...lit].map((d) => (
              <circle key={`${d.x} ${d.y}`} cx={d.x} cy={d.y} r={Math.max(d.r, 5) * k} />
            ))}
          </g>
        )}
        {/* Invisible and a little larger, so that small dots are easy to hit. */}
        <g className="targets">
          {dots.map((d, i) => (
            <circle key={i} data-dot={i} cx={d.x} cy={d.y} r={Math.max(d.r, 8) * k} />
          ))}
        </g>
        <g className="sizes" transform={`translate(${view.x} ${view.y}) scale(${k})`}>
          {legendAmounts(largest).map((amount, i) => {
            const r = radius(amount, largest);
            return (
              <g key={amount} transform={`translate(34 ${i ? 88 : 36})`}>
                <circle r={r} />
                <text x={44} dy="0.35em">
                  {eurTick(amount)}
                </text>
              </g>
            );
          })}
        </g>
      </svg>

      {pointed && (
        <Tooltip x={pointed.x} y={pointed.y}>
          <strong>{eurCompact(pointed.dot.place.amount)}</strong>
          {pointed.dot.place.recipients.slice(0, NAMED).map((r) => (
            <span key={r.name}>
              {readableName(r.name)}
              {pointed.dot.place.recipients.length > 1 && `, ${eurCompact(r.amount)}`}
            </span>
          ))}
          {pointed.dot.place.recipients.length > NAMED && (
            <span>in še {pointed.dot.place.recipients.length - NAMED}</span>
          )}
          {pointed.dot.place.is_approximate && <span>Približna lokacija</span>}
        </Tooltip>
      )}
    </div>
  );
}
