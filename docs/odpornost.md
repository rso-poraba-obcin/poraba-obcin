# Odpornost na izpade

Kaj se zgodi, ko del aplikacije ne deluje, in kako to pokazati v živo.

## Analiza: kaj odpove, kaj deluje naprej

| Izpad | Uporabnik (zemljevid, profil občine) | Novi podatki | Vrnitev v normalno stanje |
|---|---|---|---|
| UJP ne odgovarja | deluje | prenos ne uspe; po več napakah se odpre circuit breaker, backfill počaka | breaker sam poskusi znova; neuspele mesece se prenese še enkrat |
| `tzijz-ingest` | deluje | ni prenosov | samodejno; prekinjen backfill se zažene znova in preskoči končane mesece |
| `processing` | deluje, seznam posameznih plačil ne | dogodki čakajo v NATS | samodejno, dogodki se obdelajo po vrsti |
| `reference-ingest` | deluje, zemljevid prejemnikov ne | prejemniki počakajo; dogodki čakajo v NATS | samodejno, breaker poskusi znova po 10 sekundah |
| Shramba datotek (blob) | deluje | dogodek se ponavlja, prenos ne uspe | samodejno, najpozneje v dobri minuti |
| NATS | deluje | prenos ne uspe, datoteka ostane shranjena | storitve se same povežejo; neuspeli mesec se prenese še enkrat |
| `analytics-api` | stran se odpre, podatkov ni | dogodki čakajo v NATS | samodejno; na AKS tečeta dve kopiji, zato izpad ene ne moti |
| Postgres | stran se odpre, podatkov ni | dogodki čakajo ali se ponavljajo | samodejno |

Postgres je edina točka, katere izpad ustavi celotno branje. Teče v eni kopiji, ker na dveh majhnih vozliščih ni prostora za dve.

## Mehanizmi

- **Dogodki namesto neposrednih klicev.** Storitve si podatke pošiljajo prek NATS JetStream. Dogodek čaka na disku, dokler ga prejemnik ne potrdi (do 30 dni).
- **Vsaka storitev ima svojo bazo.** `analytics-api` za branje ne potrebuje nobene druge storitve, razen za zemljevid prejemnikov.
- **Ponavljanje brez konca.** Neuspel dogodek pride znova po 2, 4, 8 … največ 60 sekundah, dokler ne uspe. Dolžina izpada ni pomembna.
- **Trajna napaka se ne ponavlja.** Pokvarjena datoteka bi vedno znova dala isto napako, zato se dogodek zavrne (`event.rejected`) in sproži opozorilo. Po odpravi vzroka ga ponovno pošlje `POST /api/v1/fetches/resend` storitve `tzijz-ingest`, brez novega prenosa z UJP.
- **Ponovljen dogodek ne naredi škode.** Obdelava zamenja cel mesec, zato je rezultat enak, če pride dvakrat.
- **Circuit breaker, časovne omejitve in omejena hitrost** pri klicih UJP. Klic gRPC iz `analytics-api` v `reference-ingest` ima omejitev 2 sekundi, eno ponovitev in circuit breaker; ob izpadu samo zemljevid prejemnikov vrne 503. Odjemalec za blob odneha po nekaj sekundah, da izpad ni skrit.
- **Pripravljenost loči nujno od nenujnega.** Če manjka nenujna odvisnost, je `/health/ready` `degraded` s kodo 200 in promet teče naprej. Pri `analytics-api` in `processing` je nujna samo baza.
- **Zagon brez NATS.** `analytics-api` in `processing` začneta odgovarjati takoj, z NATS se povežeta v ozadju.

## Demo

Potrebuješ Docker Desktop in zgrajene slike (`docker compose build`).

```powershell
powershell -ExecutionPolicy Bypass -File scripts/demo-outage.ps1          # vse naenkrat, dobra minuta
powershell -ExecutionPolicy Bypass -File scripts/demo-outage.ps1 -Pause   # pred vsakim korakom čaka na Enter
```

Skripta zažene ločeno kopijo aplikacije (projekt `poraba-demo`, http://localhost:18080) z umetnimi podatki in jo na koncu odstrani. Običajno okolje, pravi podatki in pravi UJP ostanejo pri miru. Preveri tri izpade:

1. **`processing`**: nova meseca se preneseta, dva dogodka čakata, zemljevid kaže stare podatke. Po vrnitvi se pojavita oba meseca.
2. **Shramba datotek**: obdelava ne uspe, dogodek čaka na ponovitev in uspe brez posredovanja.
3. **NATS**: zemljevid deluje, `analytics-api` se brez NATS celo na novo zažene.

Z `-Keep` ostane kopija prižgana, npr. za ogled v brskalniku.
