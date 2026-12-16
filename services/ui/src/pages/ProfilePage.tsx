import { useMemo } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import {
  FilterRow,
  MonthSelect,
  useSelection,
  withoutMonth,
  YearSelect,
} from "../components/Filters";
import { MonthlyChart } from "../components/MonthlyChart";
import { Outline } from "../components/Outline";
import { Payments } from "../components/Payments";
import { Structure } from "../components/Structure";
import { Figure, Figures, LoadError } from "../components/ui";
import { urls, useGet, type Municipality, type Profile, type Recipient } from "../lib/api";
import { count, eur, eurCompact, monthLong, pct, periodOf } from "../lib/format";
import { useMapGeometry } from "../lib/geo";
import { readableAddress, readableName } from "../lib/names";
import { mapColours } from "../lib/scale";

const TOP = 15;
/** UJP hides the names of private individuals behind this one label. */
const PRIVATE_PERSON = "FIZIČNA OSEBA";

export function ProfilePage() {
  const { sifra = "" } = useParams();
  const sel = useSelection();
  const search = withoutMonth(useLocation().search);
  const profile = useGet<Profile>(sel.year ? urls.profile(sifra, sel.year) : null);
  const recipients = useGet<Recipient[]>(
    sel.year ? urls.recipients(sifra, sel.year, sel.month, TOP) : null,
  );

  // The outline has the colour this municipality has on the map the reader came from.
  const { map } = useMapGeometry();
  const all = useGet<Municipality[]>(sel.year ? urls.municipalities(sel.year) : null);
  const colour = useMemo(
    () => mapColours(all.data ?? [], sel.indicator).colours.get(sifra),
    [all.data, sel.indicator, sifra],
  );

  const p = profile.data;
  const back = (
    <Link className="back" to={{ pathname: "/", search }}>
      Nazaj na zemljevid
    </Link>
  );
  if (sel.years.error || profile.error)
    return (
      <>
        <div className="head">
          {back}
          {sel.years.data && (
            <FilterRow>
              <YearSelect sel={sel} />
            </FilterRow>
          )}
        </div>
        <LoadError of={sel.years.error ? sel.years : profile} />
      </>
    );
  if (!p)
    return (
      <div className="head">
        <div>
          {back}
          <p className="quiet">Nalaganje …</p>
        </div>
      </div>
    );

  // A month from the URL without data (e.g. an old link) counts as no selection.
  const selected = sel.month
    ? p.months.find((m) => m.period === periodOf(p.year, sel.month!))
    : undefined;
  const month = selected ? sel.month : null;
  const shown = selected?.totals ?? p.totals;
  const time = selected ? monthLong(selected.period) : `${p.year}`;
  const available = new Set(p.months.map((m) => Number(m.period.slice(5))));

  const largest = recipients.data?.[0]?.amount || 1;
  return (
    <>
      <div className="head">
        <div className="title">
          <Outline shape={map?.shapes.find((s) => s.sifra === sifra)} colour={colour} size={72} />
          <div>
            {back}
            <h1>{p.naziv}</h1>
          </div>
        </div>
        <FilterRow>
          <YearSelect sel={sel} />
          <MonthSelect sel={sel} available={available} />
        </FilterRow>
      </div>

      <div className={profile.loading ? "stale" : undefined}>
        <Figures label="Povzetek">
          <Figure label={`Poraba, ${time}`} value={eurCompact(shown.spending)} />
          <Figure
            label={`Povprečna poraba na mesec, ${p.year}`}
            value={eurCompact(p.totals.spending / p.totals.months)}
          />
          <Figure label={`Število vseh plačil, ${time}`} value={count(shown.payments)} />
          {p.totals.months < 12 && (
            <Figure label="Meseci s podatki" value={`${p.totals.months} od 12`} />
          )}
        </Figures>

        <div className="two">
          <section className="section">
            <h2>Poraba po mesecih, {p.year}</h2>
            <p className="note">Kliknite mesec za njegova plačila</p>
            <MonthlyChart profile={p} selected={month} onSelect={sel.setMonth} />
          </section>
          <section className="section">
            <h2>Sestava vseh plačil, {time}</h2>
            <p className="note">Poraba je brez plač, davkov in prenosov na lastne račune</p>
            <Structure totals={shown} />
          </section>
        </div>

        {selected && <Payments key={selected.period} sifra={p.sifra} period={selected.period} />}

        <section className={recipients.loading ? "section stale" : "section"}>
          <h2>Največji prejemniki, {time}</h2>
          <p className="note">
            Prvih {TOP} po znesku. Vključene so tudi banke; natančnejši namen pri velikem delu teh
            plačil v podatkih UJP ni naveden.
          </p>
          {recipients.error ? (
            <LoadError of={recipients} />
          ) : (
            <div className="scroll">
              <table className="recipients">
                <thead>
                  <tr>
                    <th>Prejemnik</th>
                    <th className="num">Plačila</th>
                    <th className="num">Znesek</th>
                    <th className="num">Delež porabe</th>
                    <th aria-hidden="true" />
                  </tr>
                </thead>
                <tbody>
                  {recipients.data?.map((r) => (
                    <tr key={r.name}>
                      <td title={r.name}>
                        {r.name === PRIVATE_PERSON ? "Fizične osebe skupaj" : readableName(r.name)}
                        {r.address && r.name !== PRIVATE_PERSON && (
                          <small>{readableAddress(r.address)}</small>
                        )}
                      </td>
                      <td className="num">{count(r.payments)}</td>
                      <td className="num">{eur(r.amount)}</td>
                      <td className="num">{pct(r.share)}</td>
                      <td className="bar" aria-hidden="true">
                        <i style={{ width: `${(Math.max(0, r.amount) / largest) * 100}%` }} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
