/** Typed client for analytics-api and the payment list of processing. Types mirror their
 *  OpenAPI schemas (localhost:8003/docs, localhost:8002/docs). */
import { useCallback, useEffect, useState } from "react";

export interface Totals {
  months: number;
  payments: number;
  gross: number;
  spending: number;
  salary: number;
  tax: number;
  own: number;
  /** The part of `spending` paid to builders. */
  construction: number;
  spending_share: number;
}

export interface Year {
  year: number;
  municipalities: number;
  totals: Totals;
}

export interface Municipality {
  sifra: string;
  naziv: string;
  /** null = not known at the moment */
  residents: number | null;
  totals: Totals | null;
}

export interface Profile {
  sifra: string;
  naziv: string;
  year: number;
  residents: number | null;
  totals: Totals;
  months: { period: string; totals: Totals }[];
}

export interface TypicalYear {
  spending_per_resident: number | null;
  construction_per_resident: number | null;
  /** Against the same months of the year before, 0.1 = 10% more. */
  spending_change: number | null;
  construction_change: number | null;
}

export interface YearOfMunicipality extends TypicalYear {
  year: number;
  months: number;
  residents: number | null;
  spending: number;
  construction: number;
  /** The median of all municipalities. */
  typical: TypicalYear;
}

export interface Recipient {
  name: string;
  address: string;
  payments: number;
  amount: number;
  months: number;
  share: number;
}

/** One spot on the map: everyone paid at this registered address, largest first. */
export interface Place {
  latitude: number;
  longitude: number;
  amount: number;
  is_approximate: boolean;
  source: "register" | "geoapify";
  recipients: { name: string; amount: number }[];
}

export interface RecipientPlaces {
  spending: number;
  /** The part of `spending` that `places` add up to. */
  located: number;
  places: Place[];
}

export interface Payment {
  period: string;
  line_no: number;
  paid_on: string;
  /** Decimal as a string, to keep it exact. */
  amount: string;
  recipient: string;
  address: string;
  purpose: string;
}

export interface PaymentPage {
  total: number;
  items: Payment[];
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function getJson<T>(url: string, body: string | null, signal: AbortSignal): Promise<T> {
  const res = await fetch(
    url,
    body === null
      ? { signal }
      : { signal, body, method: "POST", headers: { "Content-Type": "application/json" } },
  );
  if (!res.ok) {
    // Services answer errors with RFC 7807 problem+json; nginx with HTML when they are down.
    const problem = await res.json().catch(() => null);
    throw new ApiError(res.status, problem?.detail ?? problem?.title ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export interface Loadable<T> {
  data: T | null;
  error: Error | null;
  loading: boolean;
  reload: () => void;
}

/** GET `url` (null = not yet). Keeps the previous data while the next request runs. */
export const useGet = <T>(url: string | null) => useJson<T>(url, null);

/** GraphQL answers errors with 200 and a list, so they are turned into an ApiError here. */
export function useGraphql<T>(query: string, variables: Record<string, unknown>): Loadable<T> {
  const answer = useJson<{ data: T | null; errors?: { message: string }[] }>(
    "/api/graphql",
    JSON.stringify({ query, variables }),
  );
  const problem = answer.data?.errors?.[0];
  return {
    ...answer,
    data: problem ? null : (answer.data?.data ?? null),
    error: answer.error ?? (problem ? new ApiError(500, problem.message) : null),
  };
}

/** GET, or POST if there is a body. */
function useJson<T>(url: string | null, body: string | null): Loadable<T> {
  const [state, setState] = useState<{ data: T | null; error: Error | null; loading: boolean }>({
    data: null,
    error: null,
    loading: true,
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (url === null) return;
    const abort = new AbortController();
    setState((s) => ({ ...s, loading: true }));
    getJson<T>(url, body, abort.signal).then(
      (data) => {
        if (!abort.signal.aborted) setState({ data, error: null, loading: false });
      },
      (error: Error) => {
        if (!abort.signal.aborted) setState({ data: null, error, loading: false });
      },
    );
    return () => abort.abort();
  }, [url, body, attempt]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  return { ...state, reload };
}

const API = "/api/v1";
export const urls = {
  years: () => `${API}/years`,
  municipalities: (year: number) => `${API}/municipalities?year=${year}`,
  profile: (sifra: string, year: number) => `${API}/municipalities/${sifra}?year=${year}`,
  municipalityYears: (sifra: string) => `${API}/municipalities/${sifra}/years`,
  recipients: (sifra: string, year: number, month: number | null, limit: number) =>
    `${API}/municipalities/${sifra}/recipients?year=${year}&limit=${limit}` +
    (month ? `&month=${month}` : ""),
  recipientMap: (sifra: string, year: number, month: number | null) =>
    `${API}/municipalities/${sifra}/recipient-map?year=${year}` + (month ? `&month=${month}` : ""),
  /** Spending of one month, largest payment first. */
  payments: (sifra: string, period: string, limit: number, offset: number) =>
    `${API}/payments?obcina=${sifra}&period=${period}&category=spending&sort=amount` +
    `&limit=${limit}&offset=${offset}`,
};

/** The best covered year (latest on a tie), so one freshly ingested month of a new year
 *  does not replace a complete map with an almost empty one. */
export function defaultYear(years: Year[]): number | null {
  let best: Year | null = null;
  for (const y of years) {
    if (
      !best ||
      y.totals.months > best.totals.months ||
      (y.totals.months === best.totals.months && y.year > best.year)
    )
      best = y;
  }
  return best?.year ?? null;
}
