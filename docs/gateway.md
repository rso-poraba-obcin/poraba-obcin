# API gateway

Traefik je edini javni vhod v aplikacijo na Kubernetesu. Vse ostale storitve so dosegljive samo znotraj gruče.

| Pot | Storitev | Dostop |
|---|---|---|
| `/` | `ui` | javno |
| `/api/…` | `analytics-api` | javno |
| `/api/v1/payments` | `processing` | javno, edina javna pot te storitve |
| `/admin/ingest/…` | `tzijz-ingest` | geslo |
| `/admin/processing/…` | `processing` | geslo |
| `/admin/analytics/…` | `analytics-api` | geslo |
| `/admin/reference/…` | `reference-ingest` | geslo |
| `/monitoring/` | Grafana | prijava v Grafani |

- **HTTPS**: šifriranje se konča na gatewayu, `http://` preusmeri na `https://`. Na AKS certifikat izda Let's Encrypt, Traefik ga sam podaljšuje. Lokalno je certifikat samopodpisan, zato brskalnik opozori.
- **Prijava in pravice**: `admin` sme vse, `reader` samo brati (GET). Geslo preveri gateway in ga storitvam ne posreduje. V Secretu so samo zgoščene vrednosti gesel.
- **Omejitev hitrosti** na naslov odjemalca: 50 zahtev na sekundo, za `/admin/` 5, da gesel ni mogoče ugibati. Presežek dobi 429.
- **Dokumentacija API** v živo: `/admin/ingest/docs`, `/admin/processing/docs`, `/admin/analytics/docs`, `/admin/reference/docs`. Deluje tudi *Try it out*.
- **Nadzor**: vsaka zahteva je v dnevniku (`{service="gateway"}` v Lokiju, tudi ime računa), grafa sta na plošči *Services overview*.

## Demo

```powershell
powershell -ExecutionPolicy Bypass -File scripts/demo-gateway.ps1
```

Preveri poti, preusmeritev, oba računa in omejitev hitrosti. Lokalno je aplikacija na https://localhost:8443, gesli sta v `values-dev.yaml`. Za AKS dodaj `-Url`, `-AdminPassword` in `-ReaderPassword`.

## Kako deluje

- Poti so v datoteki ([`_gateway.tpl`](../deploy/helm/poraba/templates/_gateway.tpl)), ne v objektih Ingress. Traefik zato ne potrebuje nobenih pravic v Kubernetesu.
- Nastavitve so v `gateway` v `values.yaml`. Če je `gateway.enabled` `false`, je javna storitev `ui`, kot prej.
- Certifikat je na disku, ki deluje v vseh conah. Navadni disk je vezan na eno cono, vozlišča pa se po zagonu gruče lahko vrnejo v drugi. Brez diska bi vsak zagon zahteval nov certifikat, Let's Encrypt pa njihovo število omejuje.
- Gateway teče v eni kopiji, ker certifikata ne smeta pisati dve. Ob spremembi njegovih nastavitev je na AKS nekaj sekund nedosegljiv; ob nadgradnji ostalih storitev ne.

## AKS: enkratna priprava

Pred prvo namestitvijo ustvari gesli. Gruča mora teči:

```powershell
az aks start -g rso-rg -n rso-cluster
powershell -ExecutionPolicy Bypass -File scripts/set-gateway-passwords.ps1 -Context rso-cluster
```

Gesli izpiše samo enkrat. Isti ukaz ju pozneje zamenja. Brez njiju se namestitev iz GitHuba ustavi, preden karkoli spremeni.

Naslov je https://poraba-obcin.austriaeast.cloudapp.azure.com. Ime (`azure-dns-label-name` in `gateway.host` v `values-prod.yaml`) mora biti v regiji prosto. Prejšnji naslov IP storitve `ui` ob namestitvi preneha veljati.

Če certifikata ni, je razlog v dnevniku: `kubectl logs deploy/gateway -n poraba | Select-String acme`. Za poskuse nastavi `gateway.acme.server` na testni strežnik (naslov je v `values.yaml`), da ne porabiš omejitve.
