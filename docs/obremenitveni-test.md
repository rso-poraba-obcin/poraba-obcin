# Obremenitveni test

Koliko zahtev prenese javni del aplikacije, kaj ga omejuje in kaj je popravek prinesel.

## Test

[`loadtest/map-profile.js`](../loadtest/map-profile.js) (k6) posnema obisk: seznam let, zemljevid za zadnje in še eno naključno leto, nato profil in prejemniki dveh naključnih občin. Trije nivoji po 20 sekund: 5, 20 in 50 hkratnih uporabnikov. Vsak pošlje novo zahtevo takoj, ko dobi odgovor, zato število zahtev na sekundo pove zmogljivost. Zahteve gredo skozi nginx, kot v brskalniku.

```powershell
docker run --rm --network poraba-obcin_default -v "${PWD}/loadtest:/loadtest" grafana/k6:1.4.2 `
  run -q -e NAME=test /loadtest/map-profile.js
```

Izpiše tabelo in jo shrani v `loadtest/results/<NAME>.json`. Med testom naj na računalniku ne teče nič drugega zahtevnega.

## Ozko grlo

Zmogljivost je bila pri 5, 20 in 50 uporabnikih enaka, okoli 130 zahtev na sekundo. Več uporabnikov je pomenilo samo daljše čakanje, torej je bil en del že poln.

- `analytics-api` je porabil celo procesorsko jedro ali več, ena kopija pa Python kodo izvaja na enem jedru.
- Postgres je porabil še približno eno jedro.
- Najtežja poizvedba (prejemniki Ljubljane) traja 21 ms in uporablja indeks. Počasne poizvedbe torej ni, le isti odgovori so se vedno znova računali.

Podatki se spremenijo samo, ko pride dogodek `transactions.month.replaced`.

## Popravek

`analytics-api` končane odgovore hrani v pomnilniku ([`cache.py`](../services/analytics-api/src/analytics_api/cache.py)):

- ko pride nov mesec, kopija, ki ga zapiše, izprazni svoj predpomnilnik in prek NATS obvesti še druge;
- če se obvestilo izgubi, odgovor velja največ `RESPONSE_CACHE_SECONDS` (60 s);
- hkratne zahteve za isti odgovor ga izračunajo samo enkrat;
- hrani največ 5000 odgovorov, napak ne hrani.

Nastavitev se spremeni brez ponovnega zagona, `0` predpomnilnik izklopi. Graf zadetkov je na nadzorni plošči *Services overview*.

## Rezultat

Ista različica, isti računalnik, polna baza (27.772 mesecev), razlika je samo predpomnilnik:

| Uporabniki | Zahtev/s brez | Zahtev/s z | p95 brez | p95 z |
|---|---|---|---|---|
| 5 | 144 | 306 | 57 ms | 41 ms |
| 20 | 133 | 421 | 226 ms | 111 ms |
| 50 | 140 | 541 | 574 ms | 131 ms |

Neuspelih zahtev ni bilo. Predpomnilnik je bil na začetku prazen in se je med testom polnil (82 % zadetkov), zato je razlika na višjih nivojih večja.

- Naslednja meja je delo, ki ostane pri vsaki zahtevi v Pythonu (ogrodje, metrike, dnevnik). To rešijo dodatne kopije; na AKS tečeta dve.
- Številke veljajo za lokalni računalnik (12 jeder, k6 teče na istem), ne za AKS.
