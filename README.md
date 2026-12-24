# Poraba občin

Platforma, ki iz javnih virov samodejno zajema plačila vseh 212 slovenskih občin (UJP TZIJZ), rezultate lokalnih volitev in demografske podatke ter jih poveže. Izračuna kazalnike, kot so poraba na prebivalca, sestava plačil in spremembe porabe v letih volitev, in jih prikaže na interaktivnem zemljevidu občin.

Projekt pri predmetu Računalniške storitve v oblaku (UL FRI, 2026/27).

## Mikrostoritve

- **tzijz-ingest**: zajem plačil občin iz UJP TZIJZ
- **reference-ingest**: lokacije prejemnikov plačil (register naslovov GURS, Geoapify) in prebivalstvo občin (SURS)
- **processing**: čiščenje podatkov in prepoznavanje dobaviteljev
- **analytics-api**: agregati in kazalniki za prikaz
- **UI**: spletna aplikacija z zemljevidom (React)

Delujejo vse. Lokacije iz **reference-ingest** prikazuje zavihek *Prejemniki* na strani občine, prebivalstvo pa je osnova za porabo na prebivalca. analytics-api oboje bere prek gRPC.

Zavihek *Primerjava* bere podobne občine z eno gnezdeno poizvedbo GraphQL (`/api/graphql`, v brskalniku se odpre GraphiQL). Vse ostalo je REST.

## Struktura repozitorija

```
libs/common/          poraba_common: skupna knjižnica (konfiguracija, logi, metrike, health,
                      dogodki, NATS, odpornost, baza, blob), vgrajena v osnovno sliko
docker/python/        en Dockerfile za vse Python storitve: cilj `base` (osnovna slika) in `service`
services/<storitev>/  src/ (clean architecture), migrations/ (Alembic), tests/
services/ui/          React aplikacija, nginx (statične datoteke + posredovanje /api)
deploy/compose/       konfiguracija lokalne infrastrukture (Postgres, Prometheus, Grafana, Alloy)
deploy/helm/poraba/   Helm chart z nastavitvami za dev in prod
fixtures/ujp/         sintetične XLSX datoteke za mock UJP
docs/                 dokumentacija; docs/configuration.md je generiran
loadtest/             obremenitveni test (k6) in rezultati
```

## Lokalni zagon

Potrebuješ Docker Desktop (Compose v2).

```sh
docker compose up --build -d      # celotno testno okolje
docker compose watch              # (neobvezno) sprotno sinhroniziranje kode in restart
```

| Storitev | URL |
|---|---|
| Spletna aplikacija | http://localhost:8080 |
| tzijz-ingest (OpenAPI) | http://localhost:8001/docs |
| processing (OpenAPI) | http://localhost:8002/docs |
| analytics-api (OpenAPI) | http://localhost:8003/docs |
| reference-ingest (OpenAPI) | http://localhost:8004/docs |
| Grafana (Prometheus + Loki) | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
| NATS monitoring | http://localhost:8222 |

Preizkus celotne verige (zajem → dogodek → obdelava):

```sh
curl -X POST localhost:8001/api/v1/fetches -H 'content-type: application/json' \
     -d '{"obcina":"061","period":"2024-01"}'
curl localhost:8002/api/v1/months
curl localhost:8002/api/v1/streams/obcina:061:2024-01/events
curl -X POST localhost:8002/api/v1/admin/projections/month-status/rebuild   # replay
```

## Kubernetes

Storitve, Postgres in NATS na Kubernetes namesti Helm chart `deploy/helm/poraba`. Navodila so v [docs/kubernetes.md](docs/kubernetes.md).

## Razvoj

Python odvisnosti upravlja [uv](https://docs.astral.sh/uv/) (workspace v korenskem `pyproject.toml`).

```sh
uv sync                    # lokalno okolje za IDE
uv run pytest              # testi
uv run ruff check . && uv run ruff format .
pre-commit install         # ruff + osnovna preverjanja pred vsakim commitom
```

Spletna aplikacija (React + Vite) potrebuje Node 22; `/api` posreduje na analytics-api (`localhost:8003`) in processing (`localhost:8002`):

```sh
cd services/ui
npm ci
npm run dev                # http://localhost:5173, sprotno osveževanje
npm test && npm run build
```

Brez lokalnega Pythona lahko teste poženeš v sliki storitve (zastavici nadomestita nastavitve za pytest iz korenskega `pyproject.toml`, ki ga v sliki ni):

```sh
docker run --rm --entrypoint sh poraba/processing:local -c \
  "uv pip install -q pytest pytest-asyncio && cd /src && pytest -q -o asyncio_mode=auto --import-mode=importlib libs/common/tests services/processing/tests"
```

### Javni vhod

Na Kubernetesu je pred storitvami API gateway (Traefik): poti, HTTPS, gesla za administracijo in omejitev hitrosti. Opis in demo: [docs/gateway.md](docs/gateway.md).

### Izpadi in obremenitev

- [docs/odpornost.md](docs/odpornost.md): kaj deluje ob izpadu posameznega dela in demo `scripts/demo-outage.ps1`.
- [docs/geolokacija.md](docs/geolokacija.md): kako aplikacija najde lokacije prejemnikov plačil in kako natančno.
- [docs/obremenitveni-test.md](docs/obremenitveni-test.md): test s k6, ozko grlo in primerjava pred popravkom in po njem.

### Dokumentacija API

Specifikacije OpenAPI vseh štirih storitev so v mapi [docs/api](docs/api): oblika zahtev in odgovorov, primeri in napake. Odpreš jih lahko v orodju Swagger Editor ali Postman. Ko storitev teče, je ista dokumentacija na naslovu `/docs` (tabela zgoraj).

Po spremembi končne točke datoteke ustvari znova, sicer CI javi napako:

```sh
uv run python scripts/export_openapi.py
```

Konfiguracijski parametri vseh storitev so v [docs/configuration.md](docs/configuration.md)
(generira `poraba-config-docs`).

### Veje

- `main`: stabilna različica, iz nje se izvaja produkcijska namestitev
- `dev`: integracijska veja; funkcionalnosti se razvijajo v `feature/*` in združujejo v `dev`

## Viri podatkov

- UJP, Transakcije in izplačila (TZIJZ): https://www.ujp.gov.si
- SURS, Statistični urad RS (prebivalstvo): https://www.stat.si
- DVK, Državna volilna komisija (lokalne volitve): https://www.dvk-rs.si
- GURS, meje občin: https://www.e-prostor.gov.si
- Sorodno orodje: **Erar**, Komisija za preprečevanje korupcije, https://erar.si
