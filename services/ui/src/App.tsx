import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { withoutMonth } from "./components/Filters";
import { ListPage } from "./pages/ListPage";
import { MapPage } from "./pages/MapPage";
import { ProfilePage } from "./pages/ProfilePage";

export function App() {
  // Year and indicator live in the URL, so switching pages keeps them and links can be shared.
  const search = withoutMonth(useLocation().search);
  return (
    <>
      <header className="topbar">
        <div className="wrap">
          <Link className="brand" to={{ pathname: "/", search }}>
            Poraba občin
          </Link>
          <nav aria-label="Glavna navigacija">
            <NavLink to={{ pathname: "/", search }} end>
              Zemljevid
            </NavLink>
            <NavLink to={{ pathname: "/obcine", search }}>Občine</NavLink>
          </nav>
        </div>
      </header>
      <main className="wrap">
        <Routes>
          <Route path="/" element={<MapPage />} />
          <Route path="/obcine" element={<ListPage />} />
          <Route path="/obcine/:sifra" element={<ProfilePage tab="pregled" />} />
          <Route path="/obcine/:sifra/prejemniki" element={<ProfilePage tab="prejemniki" />} />
          <Route path="/obcine/:sifra/volitve" element={<ProfilePage tab="volitve" />} />
          <Route path="/obcine/:sifra/primerjava" element={<ProfilePage tab="primerjava" />} />
          <Route
            path="*"
            element={
              <div className="notice">
                <h2>Te strani ni</h2>
                <p>
                  <Link to="/">Nazaj na zemljevid</Link>
                </p>
              </div>
            }
          />
        </Routes>
      </main>
      <footer className="wrap">
        <p>
          Viri: plačila <a href="https://www.ujp.gov.si">UJP, TZIJZ</a> · meje občin in naslovi{" "}
          <a href="https://www.e-prostor.gov.si">GURS</a> · volitve{" "}
          <a href="https://www.dvk-rs.si">DVK</a> · prebivalci{" "}
          <a href="https://www.stat.si">SURS</a> · sorodno orodje{" "}
          <a href="https://erar.si">Erar (KPK)</a>
        </p>
      </footer>
    </>
  );
}
