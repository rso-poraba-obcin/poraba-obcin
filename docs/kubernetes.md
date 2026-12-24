# Kubernetes

Helm chart `deploy/helm/poraba` namesti vse storitve (tzijz-ingest, processing, analytics-api, reference-ingest, ui), Postgres in NATS.

| Datoteka | Namen |
|---|---|
| `values.yaml` | skupne privzete vrednosti |
| `values-dev.yaml` | lokalni Kubernetes: slike iz `docker compose build`, Azurite, lokalna gesla, vrata 8443 (HTTPS) in 8090 (preusmeritev) |
| `values-prod.yaml` | AKS: slike iz registra, zunanji Secret, po dve repliki za analytics-api in ui |

## Lokalno (Docker Desktop)

Potrebuješ Helm (`scoop install helm`) in vklopljen Kubernetes: Docker Desktop, Settings, Kubernetes, Enable Kubernetes.

```powershell
kubectl config use-context docker-desktop
docker compose build
helm upgrade --install poraba deploy/helm/poraba -f deploy/helm/poraba/values-dev.yaml -n poraba --create-namespace --wait --timeout 5m
kubectl get pods -n poraba
```

Aplikacija je na https://localhost:8443 (certifikat je samopodpisan, zato brskalnik opozori). Vhod je opisan v [gateway.md](gateway.md). Baza je ob prvi namestitvi prazna. Podatke iz docker compose (vse vrstice storitvenih baz in vse blobe iz Azurita) preneseš z:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/copy-compose-to-k8s.ps1
```

Teči morata oba, compose in gruča. Kopiranje teče znotraj gruče (`host.docker.internal`), baze in blobi hkrati. Skripta vedno uporabi kontekst `docker-desktop`, zato AKS ne more spremeniti. Ciljne tabele se pred tem izpraznijo, zato ga lahko poženeš večkrat. Baze `reference_ingest` skripta ne kopira: po kopiranju znova zaženi uvoz prejemnikov ([geolokacija.md](geolokacija.md)).

Ko nova različica doda storitev, njeno bazo ustvari Job `postgres-create-databases` pred nadgradnjo (`helm upgrade`).

Slike imajo lokalno vedno oznako `local`, zato Helm po novem `docker compose build` ne vidi spremembe. Pode znova zaženeš z:

```powershell
kubectl rollout restart deployment -n poraba
```

Odstranitev:

```powershell
helm uninstall poraba -n poraba     # podatki (PVC) ostanejo
kubectl delete namespace poraba     # izbriše tudi podatke
```

## Produkcija (AKS)

Gesel ni v gitu. Secret `poraba-secrets` ustvariš enkrat, preden namestiš chart. V geslih uporabi samo črke, števke, `-` in `_`, ker so del naslova baze.

```powershell
kubectl create namespace poraba
kubectl create secret generic poraba-secrets -n poraba `
  --from-literal=postgres-password=... `
  --from-literal=service-db-password=... `
  --from-literal=blob-connection-string="..." `
  --from-literal=grafana-admin-password=...
helm upgrade --install poraba deploy/helm/poraba -f deploy/helm/poraba/values-prod.yaml -n poraba --set image.tag=<git sha> --wait
```

Pred namestitvijo dodaj še gesli za gateway: [gateway.md](gateway.md#aks-enkratna-priprava).

## Samodejna namestitev (GitHub Actions)

Workflow `.github/workflows/ci-cd.yml` ob vsakem pushu na `main`:

1. požene iste teste kot na `dev`,
2. zgradi slike in jih objavi v `ghcr.io/rso-poraba-obcin` z oznako commita (SHA),
3. zažene AKS, če je ustavljen, in počaka na Postgres in NATS,
4. požene `helm upgrade` in preveri, da se prek javnega naslova odzivata UI in API,
5. ustavi AKS, če ga je sam zagnal.

Nadgradnja je postopna (rolling update): star pod se ustavi šele, ko je novi pripravljen. Če nova različica ne postane pripravljena, namestitev ne uspe, stari podi pa tečejo naprej.

**Vrnitev na starejšo različico**: v GitHubu znova poženi (Re-run all jobs) workflow starejšega commita na `main`. Migracije baze se ne razveljavijo.

**Gruča naj ostane prižgana**: v okolju `prod` nastavi spremenljivko `AKS_KEEP_RUNNING` na `true`. To velja za naslednje namestitve; ustavljene gruče ne zažene.

### Enkratna nastavitev

V Azure se GitHub prijavi z upravljano identiteto prek OIDC, zato gesla ni treba shraniti. Identiteta ima pravice samo na gruči:

```powershell
$cluster = az aks show -g rso-rg -n rso-cluster --query id -o tsv
az identity create -g rso-rg -n poraba-github
$principal = az identity show -g rso-rg -n poraba-github --query principalId -o tsv
az role assignment create --assignee-object-id $principal --assignee-principal-type ServicePrincipal `
  --role "Azure Kubernetes Service Contributor Role" --scope $cluster
az identity federated-credential create -g rso-rg --identity-name poraba-github -n github-prod `
  --issuer https://token.actions.githubusercontent.com --audiences api://AzureADTokenExchange `
  --subject "repo:rso-poraba-obcin@351437054/poraba-obcin@1442812474:environment:prod"
```

Številki v `--subject` sta ID-ja organizacije in repozitorija. GitHub ju doda pri repozitorijih, ustvarjenih po 15. 7. 2026.

V GitHubu:

1. Settings, Environments: ustvari okolje `prod` in pri *Deployment branches and tags* dovoli samo `main`.
2. V okolje dodaj skrivnosti `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` in `AZURE_SUBSCRIPTION_ID`:

   ```powershell
   az identity show -g rso-rg -n poraba-github --query "{AZURE_CLIENT_ID:clientId, AZURE_TENANT_ID:tenantId}"
   az account show --query id -o tsv    # AZURE_SUBSCRIPTION_ID
   ```

3. Pri vsakem od štirih paketov (Packages, Package settings, *Manage Actions access*) dodaj repozitorij `poraba-obcin` z vlogo *Write*. Paketi so bili prvič objavljeni ročno, zato workflow sicer morda nima pravice pisanja.

### Postgres ali NATS se ne zažene

Diska sta vezana na eno cono. Po zagonu gruče je lahko vozlišče v tej coni polno ali pa ga v njej ni, zato pod ostane `Pending` in namestitev ne uspe.

Postgres in NATS imata zato višjo prioriteto (`templates/priority.yaml`): če je vozlišče polno, Kubernetes z njega sam umakne druge pode. Če se vseeno ne zaženeta, preveri:

```powershell
az aks start -g rso-rg -n rso-cluster      # če je workflow gručo že ustavil
kubectl get pods -n poraba -o wide
kubectl get nodes -L topology.kubernetes.io/zone
```

- Vozlišče v coni diska je polno: na njem izbriši poda `processing` in `tzijz-ingest`. Prestavita se na drugo vozlišče in naredita prostor.
- V coni diska ni vozlišča: gručo ustavi in znova zaženi.

Nato v GitHubu znova poženi neuspeli job.

## Podatki na AKS po novi različici

Podatkov ni treba znova prenašati z računalnika: izvirne datoteke UJP so že v shrambi gruče. Po združitvi v `main`, ko je nova različica nameščena:

```powershell
# 1. Plačila na zakladniški račun države po novem niso poraba. Znova obdela samo mesece s takimi plačili.
powershell -ExecutionPolicy Bypass -File scripts/reprocess.ps1 -Context rso-cluster -Account SI56011007777000059
```

2. Lokacije prejemnikov: naloži register naslovov in enkrat zaženi uvoz ([geolokacija.md](geolokacija.md), poglavje *Uporaba*).

Ostalo se zgodi samo ob zagonu storitev: baza `reference_ingest` in novi stolpci, prebivalstvo iz SURS in plačila gradbincem za vsa leta.

Skripto lahko poženeš večkrat. Na koncu primerja vsote plačil z analitiko in se ustavi z napako, če se razlikujejo. Brez `-Account` znova obdela vse mesece; to je potrebno le po širši spremembi pravil in lokalno traja približno eno uro.

## Nadzor (Prometheus, Loki, Alloy, Grafana)

Isti sklad kot v docker compose, del istega charta (`templates/monitoring.yaml`). Vklopi ga `monitoring.enabled` (vklopljen v `values-dev.yaml` in `values-prod.yaml`).

Grafana nima svojega javnega naslova: gateway jo posreduje na poti `/monitoring/`.

| Okolje | Naslov | Prijava |
|---|---|---|
| lokalno | https://localhost:8443/monitoring/ | brez |
| AKS | https://poraba-obcin.austriaeast.cloudapp.azure.com/monitoring/ | `admin` in geslo iz Secreta |

Na AKS Secret potrebuje še ključ `grafana-admin-password`. Geslo prebereš z:

```powershell
$b64 = kubectl get secret poraba-secrets -n poraba -o jsonpath='{.data.grafana-admin-password}'
[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64))
```

- **Prometheus** samodejno najde pode z anotacijo `prometheus.io/scrape: "true"` v istem imenskem prostoru (job `services`, oznaka `service`).
- **Alloy** prek Kubernetes API bere dnevnike vseh podov v imenskem prostoru in jih pošilja v **Loki** z oznakama `project` in `service`.
- **Grafana** ima vira Prometheus in Loki ter obe nadzorni plošči.

Nadzorne plošče so koda: urejaš `deploy/compose/grafana/generate_dashboards.py`, ki JSON zapiše za compose in v chart (`files/grafana/dashboards`). Podatki Prometheusa in Lokija so v `emptyDir`, zato ob ponovni namestitvi poda izginejo.

### Opozorila iz dnevnikov

Grafana vsakih 30 sekund v Lokiju prešteje vzorce iz zadnjih 5 minut. Sprožena opozorila so v Grafani pod *Alerting* in na plošči *Services overview*. Obvestil po e-pošti ali v klepet ni.

| Opozorilo | Sproži se, ko |
|---|---|
| Event handler failed | storitev ne more obdelati dogodka: ponavlja se (`event.handler_failed`) ali je zavrnjen (`event.rejected`, `event.invalid`) |
| Circuit breaker opened | se odpre circuit breaker, npr. ker UJP ne odgovarja |
| Error spike | ena storitev zapiše več kot 5 napak |
| No logs collected | 5 minut ni nobenega dnevnika ali Loki ne odgovarja, oboje vsaj 2 minuti |

Pravila so koda, enaka za compose in chart: urejaš `deploy/compose/grafana/generate_alerts.py`.

Preizkus v ločenem imenskem prostoru, z nedosegljivim naslovom namesto UJP. Pravi UJP in obstoječi podatki ostanejo pri miru:

```powershell
helm upgrade --install poraba deploy/helm/poraba -f deploy/helm/poraba/values-dev.yaml --kube-context docker-desktop `
  -n poraba-alerttest --create-namespace --wait --timeout 5m `
  --set gateway.enabled=false --set ui.service.type=ClusterIP --set services.tzijz-ingest.config.ujp_base_url=http://ujp-down.invalid

# Dva okna: Grafana na http://localhost:3999/monitoring/ in API storitve tzijz-ingest
kubectl --context docker-desktop -n poraba-alerttest port-forward deploy/grafana 3999:3000
kubectl --context docker-desktop -n poraba-alerttest port-forward deploy/tzijz-ingest 8011:8000
```

Na http://localhost:8011/docs dvakrat poženi `POST /api/v1/fetches`. Drugi klic vrne 503, ker je breaker odprt, opozorilo pa se sproži v manj kot minuti. Na koncu:

```powershell
kubectl --context docker-desktop delete namespace poraba-alerttest
```

## Kako deluje

- **Konfiguracija**: `services.<ime>.config` postane `config.yaml` v ConfigMap; storitev ga prebere prek `CONFIG_FILE`. Sprememba konfiguracije samodejno znova zažene pode.
- **Spremembe brez ponovnega zagona**: parametri z oznako *Dynamic* v [configuration.md](configuration.md) se berejo tudi iz konfiguracijskega strežnika (NATS key-value, vedro `config`). Glej spodaj.
- **Migracije**: init container `migrate` pred vsakim zagonom požene `alembic upgrade head` in se ponavlja, dokler baza ni dosegljiva.
- **Health checks**: `startupProbe` in `livenessProbe` kličeta `/health/live`, `readinessProbe` pa `/health/ready`. Pod, ki ne doseže nujne odvisnosti, ne dobiva prometa. Kaj je nujno in kaj deluje ob izpadih, je v [odpornost.md](odpornost.md).
- **Baza na storitev**: en strežnik Postgres, vsaka storitev ima svojo bazo in vlogo.
- **Dostop od zunaj**: javen je samo gateway, glej [gateway.md](gateway.md). Ostale storitve so dosegljive le znotraj gruče.
- **Varnost podov**: brez roota, brez dodatnih pravic (capabilities) in brez žetona za Kubernetes API.

## Spreminjanje nastavitev med delovanjem

Ukaz `poraba-config` je v vsaki storitvi Python. Vrednost preveri, preden jo shrani, storitev pa jo prevzame takoj, brez ponovnega zagona.

```powershell
$ingest = "-n","poraba","deploy/tzijz-ingest","-c","tzijz-ingest","--"
kubectl exec @ingest poraba-config set ujp_min_interval_seconds 2     # počasnejši prenos z UJP
kubectl exec @ingest poraba-config set ujp_downloads_enabled false    # ustavi prenose, backfill počaka
kubectl exec @ingest poraba-config unset ujp_downloads_enabled        # nazaj na začetno vrednost
kubectl exec @ingest poraba-config set log_level DEBUG --all          # vse storitve
kubectl exec @ingest poraba-config list
```

V docker compose je enako: `docker compose exec tzijz-ingest poraba-config list`.

- Vrednost za eno storitev ima prednost pred `--all`, obe pa pred spremenljivkami okolja in datoteko.
- Trenutne vrednosti in njihov izvor pokaže `GET /config` vsake storitve. Naslov ni javen, gesla so skrita.
- Vsaka sprememba je v dnevniku (`config.changed`), zavrnjena vrednost tudi (`config.rejected`).
- Če NATS ne deluje, storitve obdržijo zadnje vrednosti. Po ponovnem zagonu NATS se sprememba lahko pozna šele čez dobro minuto.
