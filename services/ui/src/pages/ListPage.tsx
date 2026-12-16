import { useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { FilterRow, useSelection, YearSelect } from "../components/Filters";
import { LoadError } from "../components/ui";
import { urls, useGet, type Municipality, type Totals } from "../lib/api";
import { count, fold } from "../lib/format";
import { INDICATORS } from "../lib/indicators";

const COLUMNS = [
  ...INDICATORS,
  { id: "meseci", label: "Meseci", value: (t: Totals) => t.months, format: count },
];
const NAME = "naziv";

/** All municipalities in a sortable table: the same numbers as the map. */
export function ListPage() {
  const sel = useSelection();
  const { search } = useLocation();
  const list = useGet<Municipality[]>(sel.year ? urls.municipalities(sel.year) : null);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState({ key: sel.indicator.id, desc: true });

  const rows = useMemo(() => {
    const q = fold(query);
    const column = COLUMNS.find((c) => c.id === sort.key);
    const sign = sort.desc ? -1 : 1;
    return (list.data ?? [])
      .filter((m) => fold(m.naziv).includes(q))
      .sort((a, b) => {
        if (!column) return sign * a.naziv.localeCompare(b.naziv, "sl");
        // Municipalities without data stay last in both directions.
        if (!a.totals || !b.totals) return Number(!a.totals) - Number(!b.totals);
        return sign * (column.value(a.totals) - column.value(b.totals));
      });
  }, [list.data, query, sort]);

  if (sel.years.error) return <LoadError of={sel.years} />;

  const header = (key: string, label: string) => {
    const active = sort.key === key;
    return (
      <th
        key={key}
        className={key === NAME ? undefined : "num"}
        aria-sort={active ? (sort.desc ? "descending" : "ascending") : "none"}
      >
        <button
          type="button"
          onClick={() => setSort({ key, desc: active ? !sort.desc : key !== NAME })}
        >
          {label}
          <span aria-hidden="true">{active ? (sort.desc ? " ↓" : " ↑") : ""}</span>
        </button>
      </th>
    );
  };

  return (
    <>
      <div className="head">
        <h1>Občine{sel.year && `, ${sel.year}`}</h1>
        <FilterRow>
          <YearSelect sel={sel} />
          <label className="field">
            <span>Ime občine</span>
            <input
              type="search"
              value={query}
              placeholder="Ptuj"
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
        </FilterRow>
      </div>
      {list.error ? (
        <LoadError of={list} />
      ) : (
        <section className={list.loading && list.data ? "scroll stale" : "scroll"}>
          <table className="municipalities">
            <thead>
              <tr>
                {header(NAME, "Občina")}
                {COLUMNS.map((c) => header(c.id, c.label))}
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.sifra}>
                  <td>
                    <Link to={{ pathname: `/obcine/${m.sifra}`, search }}>{m.naziv}</Link>
                  </td>
                  {COLUMNS.map((c) => (
                    <td key={c.id} className="num">
                      {m.totals ? c.format(c.value(m.totals)) : "–"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {list.data && !rows.length && <p className="quiet">Nobena občina ne ustreza iskanju</p>}
        </section>
      )}
    </>
  );
}
