import { useState } from "react";
import { eur, eurTick } from "../lib/format";
import { niceTicks } from "../lib/scale";
import { column, useWidth } from "./column";
import { Tooltip } from "./ui";

const H = 220;
const M = { top: 12, right: 4, bottom: 26, left: 64 };

export interface YearValue {
  year: number;
  value: number | null;
  /** The median of all municipalities. */
  typical: number | null;
  isElection: boolean;
  /** Shown after the year when it is not complete, e.g. "11 mesecev". */
  note: string | null;
}

/** One value a year, election years darker, with a mark at the median of all municipalities.
 *  Clicking a year selects it on the whole page. */
export function YearlyChart({
  label,
  years,
  selected,
  onSelect,
}: {
  label: string;
  years: YearValue[];
  selected: number;
  onSelect: (year: number) => void;
}) {
  const { box, width } = useWidth(480);
  const [tip, setTip] = useState<{ i: number; x: number; y: number } | null>(null);

  const ticks = niceTicks(Math.max(0, ...years.flatMap((y) => [y.value ?? 0, y.typical ?? 0])));
  const top = ticks[ticks.length - 1] || 1;
  const plotH = H - M.top - M.bottom;
  const band = Math.max(0, width - M.left - M.right) / years.length;
  const barW = Math.min(28, band * 0.6);
  const y = (v: number) => M.top + plotH * (1 - v / top);
  const show = (v: number | null) => (v === null ? "ni podatkov" : eur(v));
  const title = (v: YearValue) =>
    [v.year, v.isElection && "leto volitev", v.note].filter(Boolean).join(", ");

  return (
    <div ref={box} className="chart yearly">
      <svg width={width} height={H} role="group" aria-label={label}>
        {ticks.map((t) => (
          <g key={t}>
            <line
              x1={M.left}
              x2={width - M.right}
              y1={y(t)}
              y2={y(t)}
              className={t ? "grid" : "axis"}
            />
            <text x={M.left - 10} y={y(t)} dy="0.32em" textAnchor="end" className="tick">
              {eurTick(t)}
            </text>
          </g>
        ))}
        {years.map((v, i) => {
          const x = M.left + band * i;
          return (
            <g
              key={v.year}
              tabIndex={0}
              role="button"
              aria-label={`${title(v)}: ${show(v.value)}, mediana občin ${show(v.typical)}`}
              aria-pressed={v.year === selected}
              className={[
                "col",
                tip?.i === i && "on",
                v.year === selected ? "selected" : !v.isElection && "dimmed",
              ]
                .filter(Boolean)
                .join(" ")}
              onClick={() => onSelect(v.year)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" && e.key !== " ") return;
                e.preventDefault();
                onSelect(v.year);
              }}
              onPointerMove={(e) => setTip({ i, x: e.clientX, y: e.clientY })}
              onPointerLeave={() => setTip(null)}
              onFocus={(e) => {
                const r = e.currentTarget.getBoundingClientRect();
                setTip({ i, x: r.left + r.width / 2, y: r.top + 30 });
              }}
              onBlur={() => setTip(null)}
            >
              <rect x={x} y={M.top} width={band} height={plotH + M.bottom} fill="transparent" />
              {v.value !== null && v.value > 0 && (
                <path d={column(x + (band - barW) / 2, y(v.value), barW, y(0) - y(v.value))} />
              )}
              {v.typical !== null && (
                <line
                  className="typical"
                  x1={x + band * 0.08}
                  x2={x + band * 0.92}
                  y1={y(v.typical)}
                  y2={y(v.typical)}
                />
              )}
              <text x={x + band / 2} y={H - 8} textAnchor="middle" className="tick">
                {band < 40 ? String(v.year).slice(2) : v.year}
              </text>
            </g>
          );
        })}
      </svg>
      {tip && (
        <Tooltip x={tip.x} y={tip.y}>
          <strong>{show(years[tip.i].value)}</strong>
          <span>{title(years[tip.i])}</span>
          <span>mediana občin: {show(years[tip.i].typical)}</span>
        </Tooltip>
      )}
      <details>
        <summary>Pokaži kot tabelo</summary>
        <table>
          <thead>
            <tr>
              <th>Leto</th>
              <th className="num">Občina</th>
              <th className="num">Mediana občin</th>
            </tr>
          </thead>
          <tbody>
            {years.map((v) => (
              <tr key={v.year}>
                <td>{title(v)}</td>
                <td className="num">{show(v.value)}</td>
                <td className="num">{show(v.typical)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
