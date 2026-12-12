import { useState } from "react";
import { urls, useGet, type PaymentPage } from "../lib/api";
import { count, day, eurExact, monthLong } from "../lib/format";
import { readableAddress, readableName, readablePurpose } from "../lib/names";
import { LoadError } from "./ui";

const PAGE = 10;

/** Individual payments of one month, largest first. They add up to the month's column. */
export function Payments({ sifra, period }: { sifra: string; period: string }) {
  const [page, setPage] = useState(0);
  const list = useGet<PaymentPage>(urls.payments(sifra, period, PAGE, page * PAGE));
  const total = list.data?.total ?? 0;
  const pages = Math.ceil(total / PAGE);

  return (
    <section className={list.loading && list.data ? "section stale" : "section"} aria-live="polite">
      <h2>Posamezna plačila, {monthLong(period)}</h2>
      <p className="note">
        {list.data
          ? `Vsa plačila, ki sestavljajo porabo tega meseca (${count(total)}), od največjega`
          : "Nalaganje …"}
      </p>
      <LoadError of={list} />
      {list.data && (
        <>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Datum</th>
                  <th>Prejemnik</th>
                  <th>Namen</th>
                  <th className="num">Znesek</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((p) => (
                  <tr key={p.line_no}>
                    <td className="date">{day(p.paid_on)}</td>
                    <td title={p.recipient}>
                      {readableName(p.recipient)}
                      {p.address && <small>{readableAddress(p.address)}</small>}
                    </td>
                    <td>{readablePurpose(p.purpose)}</td>
                    <td className="num">{eurExact(Number(p.amount))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {pages > 1 && (
            <div className="pager">
              <button
                type="button"
                className="plain"
                disabled={page === 0}
                onClick={() => setPage(page - 1)}
              >
                Prejšnja
              </button>
              <span>
                Stran {count(page + 1)} od {count(pages)}
              </span>
              <button
                type="button"
                className="plain"
                disabled={page + 1 >= pages}
                onClick={() => setPage(page + 1)}
              >
                Naslednja
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
