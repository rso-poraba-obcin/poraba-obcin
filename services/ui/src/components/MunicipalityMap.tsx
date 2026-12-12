import { memo, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { Municipality } from "../lib/api";
import type { MapGeometry } from "../lib/geo";
import type { Indicator } from "../lib/indicators";
import { areaColour, spacedTicks, type MapColours } from "../lib/scale";
import { Tooltip } from "./ui";

/** Towns named on the map for orientation. */
const LABELLED = new Set([
  "Ljubljana",
  "Maribor",
  "Koper/Capodistria",
  "Koper",
  "Celje",
  "Kranj",
  "Novo mesto",
  "Nova Gorica",
  "Murska Sobota",
]);

const GRADIENT = `linear-gradient(to right, ${Array.from({ length: 10 }, (_, i) => areaColour(i / 9)).join(", ")})`;

// Memoised: moving the pointer re-renders the tooltip, not 212 paths.
const Areas = memo(function Areas({
  map,
  colours,
}: {
  map: MapGeometry;
  colours: Map<string, string>;
}) {
  return map.shapes.map((s) => (
    <path
      key={s.sifra}
      d={s.d}
      data-sifra={s.sifra}
      className="area"
      style={{ fill: colours.get(s.sifra) ?? "var(--none)" }}
    />
  ));
});

export function MunicipalityMap({
  title,
  map,
  items,
  indicator,
  colours: { scale, colours, missing },
  hovered,
  onHover,
}: {
  title: ReactNode;
  map: MapGeometry;
  items: Municipality[];
  indicator: Indicator;
  colours: MapColours;
  hovered: string | null;
  onHover: (sifra: string | null) => void;
}) {
  const navigate = useNavigate();
  const { search } = useLocation();
  const [pointer, setPointer] = useState<{ x: number; y: number } | null>(null);

  const codeAt = (e: React.MouseEvent) => (e.target as SVGElement).dataset.sifra ?? null;
  const shape = hovered ? map.shapes.find((s) => s.sifra === hovered) : undefined;
  const item = hovered ? items.find((m) => m.sifra === hovered) : undefined;

  return (
    <div className="map">
      <div className="legend">
        <h2>{title}</h2>
        <p>{indicator.description}</p>
        <div className="legend-ramp" style={{ background: GRADIENT }}>
          {item?.totals && (
            <i style={{ left: `${scale.position(indicator.value(item.totals)) * 100}%` }} />
          )}
        </div>
        <div className="legend-ticks">
          {spacedTicks(scale).map((t) => (
            <span key={t} style={{ left: `${scale.position(t) * 100}%` }}>
              {indicator.tick(t)}
            </span>
          ))}
        </div>
        {missing > 0 && (
          <div className="legend-none">
            <i />
            ni podatkov
          </div>
        )}
      </div>

      <svg
        viewBox={`0 0 ${map.width} ${map.height}`}
        role="img"
        aria-label={`Zemljevid občin, kazalnik ${indicator.label}. Iste vrednosti so v tabeli na strani Občine.`}
        onPointerMove={(e) => {
          const code = codeAt(e);
          setPointer(code ? { x: e.clientX, y: e.clientY } : null);
          if (code !== hovered) onHover(code);
        }}
        onPointerLeave={() => {
          setPointer(null);
          onHover(null);
        }}
        onClick={(e) => {
          const code = codeAt(e);
          if (code) navigate({ pathname: `/obcine/${code}`, search });
        }}
      >
        <Areas map={map} colours={colours} />
        {shape && <path d={shape.d} className="area-hover" />}
        {map.shapes
          .filter((s) => LABELLED.has(s.naziv))
          .map((s) => (
            <text key={s.sifra} x={s.cx} y={s.cy} className="place">
              {s.naziv.split("/")[0]}
            </text>
          ))}
      </svg>

      {pointer && item && (
        <Tooltip {...pointer}>
          <strong>
            {item.totals ? indicator.format(indicator.value(item.totals)) : "Ni podatkov"}
          </strong>
          <span>{item.naziv}</span>
        </Tooltip>
      )}
    </div>
  );
}
