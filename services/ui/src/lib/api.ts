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
  totals: Totals | null;
}

export interface Profile {
  sifra: string;
  naziv: string;
  year: number;
  totals: Totals;
  months: { period: string; totals: Totals }[];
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

async function getJson<T>(url: string, signal: AbortSignal): Promise<T> {
  const res = await fetch(url, { signal });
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
export function useGet<T>(url: string | null): Loadable<T> {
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
    getJson<T>(url, abort.signal).then(
      (data) => {
        if (!abort.signal.aborted) setState({ data, error: null, loading: false });
      },
      (error: Error) => {
        if (!abort.signal.aborted) setState({ data: null, error, loading: false });
      },
    );
    return () => abort.abort();
  }, [url, attempt]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  return { ...state, reload };
}

const API = "/api/v1";
export const urls = {
  years: () => `${API}/years`,
  municipalities: (year: number) => `${API}/municipalities?year=${year}`,
  profile: (sifra: string, year: number) => `${API}/municipalities/${sifra}?year=${year}`,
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
