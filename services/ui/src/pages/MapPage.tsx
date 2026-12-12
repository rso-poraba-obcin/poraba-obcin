import { useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { FilterRow, IndicatorSelect, useSelection, YearSelect } from "../components/Filters";
import { MunicipalityMap } from "../components/MunicipalityMap";
import { Outline } from "../components/Outline";
import { Search } from "../components/Search";
import { Figure, Figures, LoadError, Notice } from "../components/ui";
import { urls, useGet, type Municipality } from "../lib/api";
import { count, eurCompact } from "../lib/format";
import { useMapGeometry } from "../lib/geo";
import { mapColours } from "../lib/scale";

const TOP = 10;

export function MapPage() {
  const sel = useSelection();
  const { search } = useLocation();
  const { map, geo } = useMapGeometry();
  const list = useGet<Municipality[]>(sel.year ? urls.municipalities(sel.year) : null);
  const [hovered, setHovered] = useState<string | null>(null);

  const colours = useMemo(
    () => mapColours(list.data ?? [], sel.indicator),
    [list.data, sel.indicator],
  );
  const top = useMemo(
    () =>
      (list.data ?? [])
        .flatMap((m) => (m.totals ? [{ ...m, value: sel.indicator.value(m.totals) }] : []))
        .sort((a, b) => b.value - a.value)
        .slice(0, TOP),
    [list.data, sel.indicator],
  );

  if (sel.years.error) return <LoadError of={sel.years} />;
  if (sel.years.data?.length === 0)
    return (
      <Notice title="Podatkov še ni">
        <p>Ko bo zajet in obdelan prvi mesec plačil, se bo prikazal tukaj.</p>
      </Notice>
    );

  const info = sel.yearInfo;
  return (
    <>
      <div className="head">
        <h1>Plačila slovenskih občin</h1>
        <FilterRow>
          <YearSelect sel={sel} />
          <IndicatorSelect sel={sel} />
          <Search items={list.data ?? []} />
        </FilterRow>
      </div>

      <Figures label="Vse občine skupaj">
        <Figure label="Poraba vseh občin" value={info && eurCompact(info.totals.spending)} />
        <Figure label="Vsa plačila" value={info && eurCompact(info.totals.gross)} />
        <Figure label="Število plačil" value={info && count(info.totals.payments)} />
        {info && info.municipalities < 212 && (
          <Figure label="Občine s podatki" value={`${info.municipalities} od 212`} />
        )}
      </Figures>

      {list.error || geo.error ? (
        <LoadError of={list.error ? list : geo} />
      ) : (
        <div className={list.loading && list.data ? "map-layout stale" : "map-layout"}>
          {map && list.data ? (
            <MunicipalityMap
              title={`${sel.indicator.label} po občinah, ${sel.year}`}
              map={map}
              items={list.data}
              indicator={sel.indicator}
              colours={colours}
              hovered={hovered}
              onHover={setHovered}
            />
          ) : (
            <div className="map-placeholder">Nalaganje zemljevida …</div>
          )}

          <section className="ranking">
            <h2>Prvih deset občin</h2>
            <ol>
              {top.map((m) => (
                <li key={m.sifra}>
                  <Link
                    to={{ pathname: `/obcine/${m.sifra}`, search }}
                    className={hovered === m.sifra ? "on" : undefined}
                    onPointerEnter={() => setHovered(m.sifra)}
                    onPointerLeave={() => setHovered(null)}
                  >
                    <Outline
                      shape={map?.shapes.find((s) => s.sifra === m.sifra)}
                      colour={colours.colours.get(m.sifra)}
                      size={32}
                    />
                    <span>{m.naziv}</span>
                    <span className="num">{sel.indicator.short(m.value)}</span>
                  </Link>
                </li>
              ))}
            </ol>
            <Link to={{ pathname: "/obcine", search }}>Vse občine v tabeli</Link>
          </section>
        </div>
      )}
    </>
  );
}
