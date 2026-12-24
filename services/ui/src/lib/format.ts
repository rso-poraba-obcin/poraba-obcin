const nf = (o: Intl.NumberFormatOptions) => new Intl.NumberFormat("sl-SI", o);

const eurFull = nf({ style: "currency", currency: "EUR", maximumFractionDigits: 0 });
const compact = { style: "currency", currency: "EUR", notation: "compact" } as const;
const eurShort = nf({ ...compact, minimumFractionDigits: 1, maximumFractionDigits: 1 });
const eurRound = nf({ ...compact, maximumFractionDigits: 1 });
// Slovenian locale data groups only from 5 digits; grouping always keeps columns consistent.
const int = nf({ maximumFractionDigits: 0, useGrouping: true });
const percent = nf({ style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });

const eurCents = nf({ style: "currency", currency: "EUR" });

export const eurExact = (v: number) => eurCents.format(v);
export const eur = (v: number) => eurFull.format(v);
export const eurCompact = (v: number) => eurShort.format(v);
/** For round values such as axis labels: "5 mio. €" */
export const eurTick = (v: number) => eurRound.format(v);
export const count = (v: number) => int.format(v);
export const pct = (v: number) => percent.format(v);
/** For round values such as axis labels: "5 %" */
export const pctRound = nf({ style: "percent", maximumFractionDigits: 1 }).format;

const signed = nf({ style: "percent", maximumFractionDigits: 0, signDisplay: "exceptZero" });
/** 0.124 -> "+12 %" */
export const change = (v: number | null) => (v === null ? "–" : signed.format(v));

export const MONTHS = [
  "januar",
  "februar",
  "marec",
  "april",
  "maj",
  "junij",
  "julij",
  "avgust",
  "september",
  "oktober",
  "november",
  "december",
];

/** "2016-03" -> "marec 2016" */
export function monthLong(period: string): string {
  const [y, m] = period.split("-");
  return `${MONTHS[Number(m) - 1]} ${y}`;
}

/** "2016-03" -> "mar" */
export const monthShort = (period: string) => MONTHS[Number(period.split("-")[1]) - 1].slice(0, 3);

/** (2016, 3) -> "2016-03" */
export const periodOf = (year: number, month: number) =>
  `${year}-${String(month).padStart(2, "0")}`;

/** "2016-03-09" -> "9. 3. 2016" */
export function day(date: string): string {
  const [y, m, d] = date.split("-").map(Number);
  return `${d}. ${m}. ${y}`;
}

/** Lower case without diacritics, so "sencur" finds "Šenčur". */
export const fold = (s: string) =>
  s
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .trim();
