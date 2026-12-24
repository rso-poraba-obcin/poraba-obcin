import { useMemo, useState } from "react";
import { urls, useGet, type Recipient, type RecipientPlaces } from "../lib/api";
import { count, eur, eurCompact, pct, pctRound } from "../lib/format";
import { zoomTo, type MapGeometry } from "../lib/geo";
import { readableAddress, readableName } from "../lib/names";
import { shareAtHome, toDots, type Dot } from "../lib/places";
import { RecipientMap } from "./RecipientMap";
import { LoadError } from "./ui";

const TOP = 15;
/** UJP hides the names of private individuals behind this one label. */
const PRIVATE_PERSON = "FIZIČNA OSEBA";

/** Where the money goes: a map of recipients next to the table of the largest ones.
 *  Pointing at one of them highlights it in the other. */
export function Recipients({
  sifra,
  year,
  month,
  time,
  map,
}: {
  sifra: string;
  year: number;
  month: number | null;
  /** The year or month in words. */
  time: string;
  map: MapGeometry | null;
}) {
  const table = useGet<Recipient[]>(urls.recipients(sifra, year, month, TOP));
  const places = useGet<RecipientPlaces>(urls.recipientMap(sifra, year, month));
  const [zoomed, setZoomed] = useState(false);
  const [name, setName] = useState<string | null>(null); // pointed at in the table
  const [place, setPlace] = useState<Dot | null>(null); // pointed at on the map

  const home = map?.shapes.find((s) => s.sifra === sifra);
  const dots = useMemo(
    () => (map && places.data ? toDots(places.data.places, map) : null),
    [map, places.data],
  );
  // One recipient can have several addresses, and one address several recipients.
  const byName = useMemo(() => {
    const found = new Map<string, Dot[]>();
    for (const d of dots ?? [])
      for (const r of d.place.recipients) found.set(r.name, [...(found.get(r.name) ?? []), d]);
    return found;
  }, [dots]);

  const view = zoomed && map && home ? zoomTo(home.box, map) : null;
  const visible = (d: Dot) =>
    !view ||
    (d.x >= view.x && d.x <= view.x + view.width && d.y >= view.y && d.y <= view.y + view.height);
  const dotsOf = (recipient: string) => (byName.get(recipient) ?? []).filter(visible);

  const current = place && dots?.includes(place) ? place : null;
  const named = name ? dotsOf(name) : [];
  const lit = current ? new Set([current]) : named.length ? new Set(named) : null;
  const marked = (recipient: string) =>
    current ? current.place.recipients.some((r) => r.name === recipient) : name === recipient;

  const largest = table.data?.[0]?.amount || 1;
  const usesGeoapify = places.data?.places.some((p) => p.source === "geoapify");
  return (
    <div className="recipients-layout">
      <section className={places.loading && places.data ? "section stale" : "section"}>
        <div className="section-head">
          <h2>Sedeži prejemnikov, {time}</h2>
          {dots && dots.length > 0 && (
            <div className="switch" role="group" aria-label="Prikaz zemljevida">
              <button type="button" aria-pressed={!zoomed} onClick={() => setZoomed(false)}>
                Slovenija
              </button>
              <button type="button" aria-pressed={zoomed} onClick={() => setZoomed(true)}>
                Občina
              </button>
            </div>
          )}
        </div>
        {places.error ? (
          <LoadError of={places} />
        ) : !map || !home || !dots || !places.data ? (
          <div className="map-placeholder">Nalaganje …</div>
        ) : dots.length === 0 ? (
          <p className="quiet">Za to obdobje ni prejemnikov z znano lokacijo.</p>
        ) : (
          <>
            <p className="note">
              <b>{pctRound(Math.round(shareAtHome(dots, home) * 100) / 100)}</b> prikazanega zneska
              prejmejo prejemniki s sedežem v občini
            </p>
            <RecipientMap
              map={map}
              home={home}
              dots={dots}
              lit={lit}
              zoomed={zoomed}
              onPlace={setPlace}
            />
            <p className="caption">
              Površina pike je znesek, lega pa sedež prejemnika, ne kraj, kjer je bilo delo
              opravljeno. Prikazanih je {eurCompact(places.data.located)} od{" "}
              {eurCompact(places.data.spending)} porabe. Manjkajo posamezniki, manjši prejemniki in
              naslovi brez zanesljive lokacije (od leta 2018 UJP ne navaja kraja). Lokacije: GURS,
              Register naslovov (CC BY 4.0)
              {usesGeoapify && (
                <>
                  , <a href="https://www.geoapify.com/">Geoapify</a>,{" "}
                  <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap</a>
                </>
              )}
              .
            </p>
          </>
        )}
      </section>

      <section className={table.loading && table.data ? "section stale" : "section"}>
        <h2>Največji prejemniki, {time}</h2>
        <p className="note">
          Prvih {TOP} po znesku. Vključene so tudi banke; natančnejši namen pri velikem delu teh
          plačil v podatkih UJP ni naveden.
        </p>
        {table.error ? (
          <LoadError of={table} />
        ) : (
          <div className="scroll">
            <table className="recipients">
              <thead>
                <tr>
                  <th>Prejemnik</th>
                  <th className="num">Plačila</th>
                  <th className="num">Znesek</th>
                  <th className="num">Delež porabe</th>
                </tr>
              </thead>
              <tbody>
                {table.data?.map((r) => {
                  const person = r.name === PRIVATE_PERSON;
                  const onMap = dotsOf(r.name).length > 0;
                  const show = () => setName(r.name);
                  const hide = () => setName(null);
                  return (
                    <tr
                      key={r.name}
                      className={marked(r.name) ? "on" : undefined}
                      tabIndex={onMap ? 0 : undefined}
                      onPointerEnter={(e) => e.pointerType !== "touch" && show()}
                      onPointerLeave={(e) => e.pointerType !== "touch" && hide()}
                      onFocus={show}
                      onBlur={hide}
                      onClick={show}
                    >
                      <td title={r.name}>
                        {person ? "Fizične osebe skupaj" : readableName(r.name)}
                        {!person && (
                          <small>
                            {readableAddress(r.address)}{" "}
                            {dots && !onMap && (
                              <i>
                                {r.address && "· "}
                                {byName.has(r.name) ? "zunaj prikaza" : "ni na zemljevidu"}
                              </i>
                            )}
                          </small>
                        )}
                        <span
                          className="amount-bar"
                          aria-hidden="true"
                          style={{ width: `${(Math.max(0, r.amount) / largest) * 100}%` }}
                        />
                      </td>
                      <td className="num">{count(r.payments)}</td>
                      <td className="num">{eur(r.amount)}</td>
                      <td className="num">{pct(r.share)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
