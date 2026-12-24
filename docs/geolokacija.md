# Lokacije prejemnikov plačil

Storitev `reference-ingest` poišče, kje so organizacije, ki jim občine plačujejo. Druge storitve dobijo koordinate prek gRPC ([`geocoding.proto`](../libs/common/src/poraba_common/rpc/geocoding.proto)).

## Kako deluje

1. **Zbiranje.** Novi meseci pridejo z dogodkom `transactions.month.replaced`. Starejši se enkrat uvozijo iz `analytics-api`, ker NATS hrani dogodke 30 dni.
2. **Register naslovov (GURS).** Storitev ima v svoji bazi vse hišne številke v Sloveniji (580.000) in najprej išče tam.
3. **Geoapify.** Zunanji API s ključem vpraša samo za naslove, ki jih v registru ni. Klici imajo dnevno omejitev, premor med zahtevami, ponovitve in circuit breaker. Pošlje se samo naslov, nikoli ime prejemnika.

Brez Geoapify, NATS ali shrambe blob storitev še vedno vrača znane lokacije; novi prejemniki počakajo.

## Naslovi brez kraja

UJP je do leta 2018 pisal `TRG REPUBLIKE 002, 1000 LJUBLJANA`, odtlej samo `TRG REPUBLIKE 2`. Ista ulica in številka sta lahko v več krajih. Kraj se določi po vrsti:

1. naslov je v Sloveniji samo eden,
2. isti prejemnik je imel na istem naslovu v starejših plačilih poštno številko,
3. ime pošte je v imenu prejemnika (`MESTNA KNJIŽNICA LJUBLJANA`).

Za največje prejemnike, pri katerih to ne zadošča, je kraj ročno preverjen v javnem viru: [`known_towns.csv`](../services/reference-ingest/src/reference_ingest/data/known_towns.csv). Vrstica velja samo za tega prejemnika na tem naslovu. `SLOVENSKA 58` je lahko ulica ali cesta, zato štejejo kraji z obema.

Če nič od tega ne drži, prejemnik ostane brez lokacije. Podobno ime ulice ali druga poštna številka nikoli ne zadoščata, ker sta bila v preizkusu pogosto v drugem kraju. Lokacija zato pripada prejemniku (ime in naslov), ne samo naslovu.

## Prikaz

Zavihek *Prejemniki* na strani občine pokaže, kam gre denar v izbranem letu ali mesecu. `analytics-api` (`/api/v1/municipalities/{sifra}/recipient-map`) poišče 200 največjih prejemnikov in njihove koordinate dobi prek gRPC. Pri običajni občini je tako leta 2025 na zemljevidu 74 % porabe. Površina pike je znesek; prejemniki na istem naslovu imajo skupno piko. Izbran prejemnik v tabeli osvetli svojo piko in obratno.

## Zasebnost

Samostojni podjetniki, kmetije in drugi posamezniki so lahko prijavljeni doma. Shranijo in iščejo se samo prejemniki, ki so po imenu prepoznavni kot organizacija (`is_organisation` v [`domain.py`](../services/reference-ingest/src/reference_ingest/domain.py)). Kdor ni prepoznan, šteje za posameznika.

## Natančnost

| Meritev | Rezultat |
|---|---|
| Leto 2016 na lokalnem Kubernetesu: delež zneska organizacij z lokacijo | 99,3 % |
| Vsa leta 2016–2026 na lokalnem Kubernetesu, samo register | 89,1 % |
| Naslovi s poštno številko, ki smo jo skrili: ista lokacija | 99,88 % |
| Naslovi s krajem, ki je tudi ime občine: točka je v tej občini | 99,0 % |

Točka je **sedež** prejemnika, ne kraj, kjer je bilo delo opravljeno. Med prejemniki so tudi banke (leta 2016 15 % zneska).

## Uporaba

Primeri so za lokalni Kubernetes. Vse poti so v `/admin/reference/docs`.

```powershell
# 1. Register naslovov: ustvari datoteko (prenese 90 MB) in jo naloži. Ponovi nekajkrat na leto.
python scripts/build_address_register.py address-register.csv.gz     # izpiše source_date
curl.exe -k -u admin:local-dev-only -T address-register.csv.gz -H "Content-Type: application/gzip" "https://localhost:8443/admin/reference/api/v1/register?source_date=2026-12-20"

# 2. Uvoz prejemnikov starejših mesecev (enkrat)
curl.exe -k -u admin:local-dev-only -X POST https://localhost:8443/admin/reference/api/v1/imports

# 3. Napredek
curl.exe -k -u reader:local-read-only https://localhost:8443/admin/reference/api/v1/recipients/summary
```

**Ključ Geoapify** (brezplačen, https://myprojects.geoapify.com): lokalno dodaj ukazu `helm upgrade` `--set secrets.geoapifyApiKey=...`, v docker compose `GEOAPIFY_API_KEY` v `.env`. V zunanjem Secretu je to ključ `geoapify-api-key`. Brez njega storitev deluje, manjkajoči naslovi pa čakajo.

Med delovanjem se spremenita `geoapify_enabled` in `geoapify_daily_limit`:

```powershell
kubectl --context docker-desktop -n poraba exec deploy/reference-ingest -c reference-ingest -- poraba-config set geoapify_enabled false
```

Preimenovane ulice, ki jih UJP še piše po starem, so v [`corrections.csv`](../services/reference-ingest/src/reference_ingest/data/corrections.csv).

## Viri

- Register naslovov, Geodetska uprava Republike Slovenije, CC BY 4.0, prek zrcala [stefanb/gurs-rpe](https://github.com/stefanb/gurs-rpe).
- [Geoapify](https://www.geoapify.com/) in [© OpenStreetMap](https://www.openstreetmap.org/copyright). Oba je treba navesti ob prikazu.
