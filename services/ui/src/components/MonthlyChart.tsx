import { useLayoutEffect, useRef, useState } from "react";
import type { Profile } from "../lib/api";
import { eur, eurTick, monthLong, monthShort, periodOf } from "../lib/format";
import { niceTicks } from "../lib/scale";
import { Tooltip } from "./ui";

const H = 240;
const M = { top: 12, right: 4, bottom: 26, left: 80 };

/** Column with a slightly rounded top and a square base. */
function column(x: number, y: number, w: number, h: number): string {
  const r = Math.min(2, w / 2, h);
  return `M${x},${y + h}v${-(h - r)}q0,${-r} ${r},${-r}h${w - 2 * r}q${r},0 ${r},${r}v${h - r}z`;
}

/** Spending by month; clicking a month selects it, clicking it again clears the selection.
 *  Always draws all 12 months, so missing ones are visible gaps. */
export function MonthlyChart({
  profile,
  selected,
  onSelect,
}: {
  profile: Profile;
  selected: number | null;
  onSelect: (month: number | null) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [tip, setTip] = useState<{ i: number; x: number; y: number } | null>(null);

  // Measured before the first paint, so the chart never shows at a wrong width.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    setWidth(el.clientWidth);
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const byPeriod = new Map(profile.months.map((m) => [m.period, m.totals.spending]));
  const months = Array.from({ length: 12 }, (_, i) => {
    const period = periodOf(profile.year, i + 1);
    return { period, value: byPeriod.get(period) ?? null };
  });
  const ticks = niceTicks(Math.max(0, ...months.map((m) => m.value ?? 0)));
  const top = ticks[ticks.length - 1] || 1;
  const plotH = H - M.top - M.bottom;
  const band = Math.max(0, width - M.left - M.right) / 12;
  const barW = Math.min(24, band * 0.6);
  const y = (v: number) => M.top + plotH * (1 - v / top);
  const readout = (m: (typeof months)[number]) => (m.value === null ? "ni podatkov" : eur(m.value));

  const toggle = (i: number) => {
    if (months[i].value !== null) onSelect(selected === i + 1 ? null : i + 1);
  };

  return (
    <div ref={box} className="chart">
      <svg width={width} height={H} role="group" aria-label={`Poraba po mesecih, ${profile.year}`}>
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
        {months.map((m, i) => {
          const x = M.left + band * i;
          return (
            <g
              key={m.period}
              tabIndex={m.value === null ? -1 : 0}
              role="button"
              aria-label={`${monthLong(m.period)}: ${readout(m)}`}
              aria-pressed={selected === i + 1}
              aria-disabled={m.value === null}
              className={[
                "col",
                tip?.i === i && "on",
                selected === i + 1 && "selected",
                selected && selected !== i + 1 && "dimmed",
              ]
                .filter(Boolean)
                .join(" ")}
              onClick={() => toggle(i)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" && e.key !== " ") return;
                e.preventDefault();
                toggle(i);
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
              {m.value !== null && m.value > 0 && (
                <path d={column(x + (band - barW) / 2, y(m.value), barW, y(0) - y(m.value))} />
              )}
              <text x={x + band / 2} y={H - 8} textAnchor="middle" className="tick">
                {band < 30 ? monthShort(m.period)[0] : monthShort(m.period)}
              </text>
            </g>
          );
        })}
      </svg>
      {tip && (
        <Tooltip x={tip.x} y={tip.y}>
          <strong>{readout(months[tip.i])}</strong>
          <span>{monthLong(months[tip.i].period)}</span>
        </Tooltip>
      )}
      <details>
        <summary>Pokaži kot tabelo</summary>
        <table>
          <thead>
            <tr>
              <th>Mesec</th>
              <th className="num">Poraba</th>
            </tr>
          </thead>
          <tbody>
            {months.map((m) => (
              <tr key={m.period}>
                <td>{monthLong(m.period)}</td>
                <td className="num">{readout(m)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
