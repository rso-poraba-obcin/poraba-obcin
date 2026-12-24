import type { CSSProperties } from "react";
import { Link, useLocation } from "react-router-dom";
import { useGraphql } from "../lib/api";
import { count, eur, pct } from "../lib/format";
import { readableName } from "../lib/names";
import { LoadError, Notice } from "./ui";

/** Everything the table needs in one request; the types below mirror it. */
const QUERY = `
query Comparison($sifra: String!, $year: Int!) {
  municipality(sifra: $sifra, year: $year) {
    ...Row
    similar(limit: 5) { ...Row }
  }
}
fragment Row on Municipality {
  sifra
  naziv
  residents
  density
  totals { spending construction gross salary }
  recipients(limit: 3) { name share }
}`;

interface Row {
  sifra: string;
  naziv: string;
  residents: number | null;
  density: number | null;
  totals: { spending: number; construction: number; gross: number; salary: number } | null;
  recipients: { name: string; share: number }[];
}

interface Answer {
  municipality: (Row & { similar: Row[] | null }) | null;
}

const perResident = (amount: number | undefined, m: Row) =>
  amount !== undefined && m.residents ? amount / m.residents : null;

/** The municipality next to those of similar size and density. */
export function Comparison({ sifra, year }: { sifra: string; year: number }) {
  const { search } = useLocation();
  const answer = useGraphql<Answer>(QUERY, { sifra, year });
  if (answer.error) return <LoadError of={answer} />;
  const own = answer.data?.municipality;
  if (!own) return <p className="quiet">Nalaganje …</p>;
  if (!own.similar)
    return (
      <Notice title="Primerjava trenutno ni mogoča">
        <p>Podatki o številu prebivalcev niso dosegljivi. Poskusite znova čez nekaj trenutkov.</p>
        <button type="button" className="plain" onClick={answer.reload}>
          Poskusi znova
        </button>
      </Notice>
    );

  const rows = [own, ...own.similar];
  const most = (of: (m: Row) => number | null) => Math.max(1, ...rows.map((m) => of(m) ?? 0));
  const spending = (m: Row) => perResident(m.totals?.spending, m);
  const construction = (m: Row) => perResident(m.totals?.construction, m);
  const [mostSpending, mostConstruction] = [most(spending), most(construction)];

  return (
    <section className={answer.loading ? "section first stale" : "section first"}>
      <h2>Podobne občine, {year}</h2>
      <p className="note">
        Pet občin, ki so tej najbližje po številu prebivalcev in gostoti poselitve
      </p>
      <div className="scroll">
        <table className="comparison">
          <thead>
            <tr>
              <th>Občina</th>
              <th className="num">Prebivalci</th>
              <th className="num density">Na km²</th>
              <th className="num">Poraba na prebivalca</th>
              <th className="num">Gradbincem na prebivalca</th>
              <th className="num">Delež plač</th>
              <th>Največji prejemniki, delež porabe</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={m.sifra} className={m === own ? "own" : undefined}>
                <td>
                  {m === own ? (
                    m.naziv
                  ) : (
                    <Link to={{ pathname: `/obcine/${m.sifra}/primerjava`, search }}>
                      {m.naziv}
                    </Link>
                  )}
                </td>
                <td className="num">{m.residents === null ? "–" : count(m.residents)}</td>
                <td className="num density">{m.density === null ? "–" : count(m.density)}</td>
                <Amount value={spending(m)} most={mostSpending} />
                <Amount value={construction(m)} most={mostConstruction} />
                <td className="num">
                  {m.totals?.gross ? pct(m.totals.salary / m.totals.gross) : "–"}
                </td>
                <td>
                  <ol>
                    {m.recipients.map((r) => (
                      <li key={r.name}>
                        <span title={r.name}>{readableName(r.name)}</span>
                        <span className="num">{pct(r.share)}</span>
                      </li>
                    ))}
                  </ol>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="caption prose">
        Občine se razlikujejo tudi po nalogah: mestne občine plačujejo še javni prevoz in ustanove,
        ki jih uporabljajo tudi okoliški prebivalci. Banke so med prejemniki, kadar odkupijo
        terjatve izvajalcev ali jim občina vrača posojila.
      </p>
    </section>
  );
}

function Amount({ value, most }: { value: number | null; most: number }) {
  if (value === null) return <td className="num">–</td>;
  const style: CSSProperties = { width: `${(value / most) * 100}%` };
  return (
    <td className="num">
      {eur(value)}
      <span className="amount-bar" style={style} />
    </td>
  );
}
