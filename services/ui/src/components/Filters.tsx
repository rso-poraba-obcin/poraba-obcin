import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { defaultYear, urls, useGet, type Year } from "../lib/api";
import { MONTHS } from "../lib/format";
import { findIndicator, INDICATORS } from "../lib/indicators";

/** The query without the month, for links that leave the profile. */
export function withoutMonth(search: string): string {
  const params = new URLSearchParams(search);
  params.delete("mesec");
  return params.toString();
}

/** Selected year, month and indicator, kept in the URL (?leto=2016&mesec=9&kazalnik=poraba). */
export function useSelection() {
  const [params, setParams] = useSearchParams();
  const years = useGet<Year[]>(urls.years());
  const asked = Number(params.get("leto"));
  const known = years.data?.some((y) => y.year === asked);
  const year = years.data ? (known ? asked : defaultYear(years.data)) : null;

  const askedMonth = Number(params.get("mesec"));
  const month =
    Number.isInteger(askedMonth) && askedMonth >= 1 && askedMonth <= 12 ? askedMonth : null;

  const set = (changes: Record<string, string | null>) =>
    setParams(
      (p) => {
        for (const [key, value] of Object.entries(changes))
          if (value === null) p.delete(key);
          else p.set(key, value);
        return p;
      },
      { replace: true },
    );

  return {
    years,
    year,
    month,
    yearInfo: years.data?.find((y) => y.year === year) ?? null,
    indicator: findIndicator(params.get("kazalnik")),
    setYear: (y: number) => set({ leto: String(y), mesec: null }),
    setMonth: (m: number | null) => set({ mesec: m ? String(m) : null }),
    setIndicator: (id: string) => set({ kazalnik: id }),
  };
}

export type Selection = ReturnType<typeof useSelection>;

export function YearSelect({ sel }: { sel: Selection }) {
  return (
    <label className="field">
      <span>Leto</span>
      <select
        value={sel.year ?? ""}
        disabled={!sel.year}
        onChange={(e) => sel.setYear(Number(e.target.value))}
      >
        {[...(sel.years.data ?? [])].reverse().map((y) => (
          <option key={y.year} value={y.year}>
            {y.year}
          </option>
        ))}
      </select>
    </label>
  );
}

export function MonthSelect({ sel, available }: { sel: Selection; available: Set<number> }) {
  return (
    <label className="field">
      <span>Mesec</span>
      <select
        value={sel.month ?? ""}
        onChange={(e) => sel.setMonth(e.target.value ? Number(e.target.value) : null)}
      >
        <option value="">vse leto</option>
        {MONTHS.map((name, i) => (
          <option key={name} value={i + 1} disabled={!available.has(i + 1)}>
            {name}
          </option>
        ))}
      </select>
    </label>
  );
}

export function IndicatorSelect({ sel }: { sel: Selection }) {
  return (
    <label className="field">
      <span>Kazalnik</span>
      <select value={sel.indicator.id} onChange={(e) => sel.setIndicator(e.target.value)}>
        {INDICATORS.map((i) => (
          <option key={i.id} value={i.id}>
            {i.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function FilterRow({ children }: { children: ReactNode }) {
  return <div className="filters">{children}</div>;
}
