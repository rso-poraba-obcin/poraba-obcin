import { useMemo } from "react";
import { Link, NavLink, useLocation, useParams } from "react-router-dom";
import { Comparison } from "../components/Comparison";
import { Elections } from "../components/Elections";
import { FilterRow, MonthSelect, useSelection, withoutMonth } from "../components/Filters";
import { MonthlyChart } from "../components/MonthlyChart";
import { Outline } from "../components/Outline";
import { Payments } from "../components/Payments";
import { Recipients } from "../components/Recipients";
import { Structure } from "../components/Structure";
import { Timeline } from "../components/Timeline";
import { Figure, Figures, LoadError } from "../components/ui";
import { urls, useGet, type Municipality, type Profile } from "../lib/api";
import { count, eur, eurCompact, monthLong, periodOf } from "../lib/format";
import { useMapGeometry } from "../lib/geo";
import { mapColours } from "../lib/scale";

const TABS = [
  { id: "pregled", label: "Pregled" },
  { id: "prejemniki", label: "Prejemniki" },
  { id: "volitve", label: "Volitve" },
  { id: "primerjava", label: "Primerjava" },
] as const;

export type Tab = (typeof TABS)[number]["id"];

export function ProfilePage({ tab }: { tab: Tab }) {
  const { sifra = "" } = useParams();
  const sel = useSelection();
  const location = useLocation();
  const search = withoutMonth(location.search);
  const profile = useGet<Profile>(sel.year ? urls.profile(sifra, sel.year) : null);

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
  const naziv = p?.naziv ?? all.data?.find((m) => m.sifra === sifra)?.naziv;
  // The same place in every state, so the slider is not replaced while it is dragged.
  const timeline = <Timeline sel={sel} municipality={naziv ? { sifra, naziv } : null} />;
  if (sel.years.error || profile.error)
    return (
      <>
        <div className="head">
          <div>
            {back}
            {naziv && <h1>{naziv}</h1>}
          </div>
        </div>
        {sel.years.data && timeline}
        <LoadError of={sel.years.error ? sel.years : profile} />
      </>
    );
  if (!p)
    return (
      <>
        <div className="head">
          <div>
            {back}
            <p className="quiet">Nalaganje …</p>
          </div>
        </div>
        {timeline}
      </>
    );

  // A month from the URL without data (e.g. an old link) counts as no selection.
  const selected = sel.month
    ? p.months.find((m) => m.period === periodOf(p.year, sel.month!))
    : undefined;
  const month = selected ? sel.month : null;
  const shown = selected?.totals ?? p.totals;
  const time = selected ? monthLong(selected.period) : `${p.year}`;
  const available = new Set(p.months.map((m) => Number(m.period.slice(5))));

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
        {(tab === "pregled" || tab === "prejemniki") && (
          <FilterRow>
            <MonthSelect sel={sel} available={available} />
          </FilterRow>
        )}
      </div>
      {timeline}

      <nav className="tabs" aria-label="Pogledi občine">
        {TABS.map(({ id, label }) => (
          <NavLink
            key={id}
            to={{
              pathname: `/obcine/${sifra}${id === "pregled" ? "" : `/${id}`}`,
              search: location.search,
            }}
            end
          >
            {label}
          </NavLink>
        ))}
      </nav>

      {tab === "prejemniki" && (
        <Recipients sifra={p.sifra} year={p.year} month={month} time={time} map={map} />
      )}
      {tab === "volitve" && <Elections sifra={p.sifra} year={p.year} sel={sel} />}
      {tab === "primerjava" && <Comparison sifra={p.sifra} year={p.year} />}
      {tab === "pregled" && (
        <div className={profile.loading ? "stale" : undefined}>
          <Figures label="Povzetek">
            <Figure label={`Poraba, ${time}`} value={eurCompact(shown.spending)} />
            {p.residents !== null && (
              <Figure
                label={`Poraba na prebivalca, ${time}`}
                value={eur(shown.spending / p.residents)}
              />
            )}
            <Figure
              label={`Povprečna poraba na mesec, ${p.year}`}
              value={eurCompact(p.totals.spending / p.totals.months)}
            />
            <Figure label={`Število vseh plačil, ${time}`} value={count(shown.payments)} />
            {p.residents !== null && <Figure label="Prebivalci" value={count(p.residents)} />}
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
        </div>
      )}
    </>
  );
}
