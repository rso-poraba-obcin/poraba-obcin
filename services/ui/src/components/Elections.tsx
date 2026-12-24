import { median, electionResults } from "../lib/elections";
import { urls, useGet, type YearOfMunicipality } from "../lib/api";
import { change, day } from "../lib/format";
import { useMayors } from "../lib/mayors";
import type { Selection } from "./Filters";
import { LoadError } from "./ui";
import { YearlyChart, type YearValue } from "./YearlyChart";

/** Does this municipality spend more in election years, and more than the others? */
export function Elections({ sifra, year, sel }: { sifra: string; year: number; sel: Selection }) {
  const years = useGet<YearOfMunicipality[]>(urls.municipalityYears(sifra));
  const mayors = useMayors();
  if (years.error) return <LoadError of={years} />;
  if (!years.data || !mayors) return <p className="quiet">Nalaganje …</p>;

  const isElection = (y: number) => mayors.elections.some((e) => e.year === y);
  const values = (key: "spending_per_resident" | "construction_per_resident"): YearValue[] =>
    years.data!.map((y) => ({
      year: y.year,
      value: y[key],
      typical: y.typical[key],
      isElection: isElection(y.year),
      note: y.months < 12 ? `podatki za ${y.months} od 12 mesecev` : null,
    }));

  const results = electionResults(years.data, mayors.elections, mayors.mayors[sifra] ?? []);
  const others = years.data.filter((y) => !isElection(y.year));
  const partial = results.find((r) => r.spending.months < 12);

  return (
    <div className={years.loading ? "stale" : undefined}>
      <div className="two even">
        <section className="section">
          <h2>Poraba na prebivalca</h2>
          <p className="note">Leta volitev so poudarjena, črta je mediana vseh občin</p>
          <YearlyChart
            label="Poraba na prebivalca po letih"
            years={values("spending_per_resident")}
            selected={year}
            onSelect={sel.setYear}
          />
        </section>
        <section className="section">
          <h2>Plačila gradbincem na prebivalca</h2>
          <p className="note">Del porabe: ceste, stavbe, komunalni vodi</p>
          <YearlyChart
            label="Plačila gradbincem na prebivalca po letih"
            years={values("construction_per_resident")}
            selected={year}
            onSelect={sel.setYear}
          />
        </section>
      </div>

      <section className="section">
        <h2>Leto volitev v primerjavi z letom prej</h2>
        <p className="note">
          Mediana pove, koliko se je v istem času spremenilo drugod: polovica občin je nad njo,
          polovica pod njo
        </p>
        <div className="scroll">
          <table className="elections">
            <thead>
              <tr>
                <th>Volitve</th>
                <th>Na čelu občine</th>
                <th className="num">Poraba</th>
                <th className="num">mediana občin</th>
                <th className="num">Gradbincem</th>
                <th className="num">mediana občin</th>
              </tr>
            </thead>
            <tbody>
              {results.map(({ election, mayor, isNew, spending }) => (
                <tr key={election.year}>
                  <td className="date">{day(election.first)}</td>
                  <td>
                    {mayor ?? "–"}
                    {mayor && <small>{isNew ? "menjava" : "ponovna izvolitev"}</small>}
                  </td>
                  <td className="num">{change(spending.spending_change)}</td>
                  <td className="num quiet">{change(spending.typical.spending_change)}</td>
                  <td className="num">{change(spending.construction_change)}</td>
                  <td className="num quiet">{change(spending.typical.construction_change)}</td>
                </tr>
              ))}
              <tr>
                <td colSpan={2}>Običajno leto brez volitev</td>
                <td className="num">{change(median(others.map((y) => y.spending_change)))}</td>
                <td className="num quiet">
                  {change(median(others.map((y) => y.typical.spending_change)))}
                </td>
                <td className="num">{change(median(others.map((y) => y.construction_change)))}</td>
                <td className="num quiet">
                  {change(median(others.map((y) => y.typical.construction_change)))}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p className="caption prose">
          {partial &&
            `Leto ${partial.election.year} še ni celo, zato je primerjano z istimi ${partial.spending.months} meseci leta prej. `}
          Troje volitev je malo za trdne sklepe, zneski pa niso popravljeni za inflacijo in evropska
          sredstva. Gradbinci so prepoznani po imenu podjetja. Če je njihovo terjatev odkupila
          banka, plačila tu ni.
        </p>
      </section>
    </div>
  );
}
