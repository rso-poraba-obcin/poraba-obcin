/** Elected mayors and election days (public/zupani.json, built by scripts/build_mayors.py). */
import { useGet } from "./api";

export interface Term {
  /** Day of the deciding round, ISO. */
  from: string;
  name: string;
}

export interface Election {
  year: number;
  first: string;
  second: string;
}

export interface Mayors {
  elections: Election[];
  /** Municipality code -> terms, oldest first. One person keeps one spelling. */
  mayors: Record<string, Term[]>;
}

/** One person in office without a break, over one or more terms. */
export interface Tenure {
  name: string;
  /** Election days, the first one starts the tenure. */
  elected: string[];
  /** Election day of the next mayor; null = still in office. */
  until: string | null;
}

/** A day on the time axis: "2022-07-02" -> 2022.5 */
export function timeOf(date: string): number {
  const year = Number(date.slice(0, 4));
  const start = Date.UTC(year, 0, 1);
  return year + (Date.parse(date) - start) / (Date.UTC(year + 1, 0, 1) - start);
}

export function tenures(terms: Term[]): Tenure[] {
  const result: Tenure[] = [];
  for (const { from, name } of terms) {
    const last = result.at(-1);
    if (last?.name === name) last.elected.push(from);
    else {
      if (last) last.until = from;
      result.push({ name, elected: [from], until: null });
    }
  }
  return result;
}

/** Everyone who was mayor for at least a part of the year. */
export const inYear = (all: Tenure[], year: number): Tenure[] =>
  all.filter((t) => timeOf(t.elected[0]) < year + 1 && (!t.until || timeOf(t.until) > year));

/** In how many municipalities did the election bring somebody new? */
export function newMayors(mayors: Mayors["mayors"], election: Election): number {
  return Object.values(mayors).filter((terms) => {
    const i = terms.findIndex((t) => t.from === election.first || t.from === election.second);
    return i > 0 && terms[i].name !== terms[i - 1].name;
  }).length;
}

export const useMayors = () => useGet<Mayors>("/zupani.json").data;
