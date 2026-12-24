/** Spending around the local elections (the tab "Volitve"). */
import type { YearOfMunicipality } from "./api";
import type { Election, Term } from "./mayors";

export interface ElectionResult {
  election: Election;
  /** null = nobody was elected on these days (elections in Slovenian municipalities can fail) */
  mayor: string | null;
  isNew: boolean;
  /** The year of the election; its changes are against the same months of the year before. */
  spending: YearOfMunicipality;
}

/** Elections in the years with payments that have a year before to compare with. */
export function electionResults(
  years: YearOfMunicipality[],
  elections: Election[],
  terms: Term[],
): ElectionResult[] {
  return elections.flatMap((election) => {
    const spending = years.find((y) => y.year === election.year);
    if (!spending || spending.spending_change === null) return [];
    const i = terms.findIndex((t) => t.from === election.first || t.from === election.second);
    return [
      {
        election,
        mayor: terms[i]?.name ?? null,
        isNew: i > 0 && terms[i].name !== terms[i - 1].name,
        spending,
      },
    ];
  });
}

export function median(values: (number | null)[]): number | null {
  const known = values.filter((v) => v !== null).sort((a, b) => a - b);
  if (!known.length) return null;
  const half = Math.floor(known.length / 2);
  return known.length % 2 ? known[half] : (known[half - 1] + known[half]) / 2;
}
