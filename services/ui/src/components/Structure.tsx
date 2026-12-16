import type { Totals } from "../lib/api";
import { eur, pct } from "../lib/format";

const PARTS = [
  { key: "spending", label: "Poraba" },
  { key: "own", label: "Prenosi na lastne račune" },
  { key: "tax", label: "Davki in prispevki" },
  { key: "salary", label: "Plače" },
] as const;

/** How all payments split into categories: a thin bar plus the figures. */
export function Structure({ totals }: { totals: Totals }) {
  const share = (v: number) => (totals.gross ? v / totals.gross : 0);
  return (
    <div className="structure">
      <div className="split" aria-hidden="true">
        {PARTS.filter((p) => totals[p.key] > 0).map((p) => (
          <i key={p.key} className={`part-${p.key}`} style={{ flexGrow: totals[p.key] }} />
        ))}
      </div>
      <table>
        <tbody>
          {PARTS.map((p) => (
            <tr key={p.key}>
              <td>
                <i className={`swatch part-${p.key}`} />
                {p.label}
              </td>
              <td className="num">{eur(totals[p.key])}</td>
              <td className="num quiet">{pct(share(totals[p.key]))}</td>
            </tr>
          ))}
          <tr className="total">
            <td>Vsa plačila</td>
            <td className="num">{eur(totals.gross)}</td>
            <td />
          </tr>
        </tbody>
      </table>
    </div>
  );
}
