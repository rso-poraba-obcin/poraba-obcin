# Kubernetes

Helm chart `deploy/helm/poraba` namesti vse štiri storitve (tzijz-ingest, processing, analytics-api, ui), Postgres in NATS.

| Datoteka | Namen |
|---|---|
| `values.yaml` | skupne privzete vrednosti |
| `values-dev.yaml` | lokalni Kubernetes: slike iz `docker compose build`, Azurite, lokalna gesla, vrata 8090 |
| `values-prod.yaml` | AKS: slike iz registra, zunanji Secret, po dve repliki za analytics-api in ui |

## Lokalno (Docker Desktop)

Potrebuješ Helm (`scoop install helm`) in vklopljen Kubernetes: Docker Desktop, Settings, Kubernetes, Enable Kubernetes.

```powershell
kubectl config use-context docker-desktop
docker compose build
helm upgrade --install poraba deploy/helm/poraba -f deploy/helm/poraba/values-dev.yaml -n poraba --create-namespace --wait --timeout 5m
kubectl get pods -n poraba
```

Aplikacija je na http://localhost:8090. Baza je ob prvi namestitvi prazna. Podatke iz docker compose (vse vrstice storitvenih baz in vse blobe iz Azurita) preneseš z:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/copy-compose-to-k8s.ps1
```

Teči morata oba, compose in gruča. Kopiranje teče znotraj gruče (`host.docker.internal`), ciljne tabele se pred tem izpraznijo, zato ga lahko poženeš večkrat.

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

```powershell
az aks start -g rso-rg -n rso-cluster      # če je workflow gručo že ustavil
kubectl get pods -n poraba -o wide
kubectl get nodes -L topology.kubernetes.io/zone
```

- Vozlišče v coni diska je polno: na njem izbriši poda `processing` in `tzijz-ingest`. Prestavita se na drugo vozlišče in naredita prostor.
- V coni diska ni vozlišča: gručo ustavi in znova zaženi.

Nato v GitHubu znova poženi neuspeli job.

## Nadzor (Prometheus, Loki, Alloy, Grafana)

Isti sklad kot v docker compose, del istega charta (`templates/monitoring.yaml`). Vklopi ga `monitoring.enabled` (vklopljen v `values-dev.yaml` in `values-prod.yaml`).

Grafana nima svojega javnega naslova: nginx v storitvi `ui` jo posreduje na poti `/monitoring/`.

| Okolje | Naslov | Prijava |
|---|---|---|
| lokalno | http://localhost:8090/monitoring/ | brez |
| AKS | http://&lt;EXTERNAL-IP storitve ui&gt;/monitoring/ | `admin` in geslo iz Secreta |

Na AKS Secret potrebuje še ključ `grafana-admin-password`. Geslo prebereš z:

```powershell
$b64 = kubectl get secret poraba-secrets -n poraba -o jsonpath='{.data.grafana-admin-password}'
[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64))
```

- **Prometheus** samodejno najde pode z anotacijo `prometheus.io/scrape: "true"` v istem imenskem prostoru (job `services`, oznaka `service`).
- **Alloy** prek Kubernetes API bere dnevnike vseh podov v imenskem prostoru in jih pošilja v **Loki** z oznakama `project` in `service`.
- **Grafana** ima vira Prometheus in Loki ter obe nadzorni plošči.

Nadzorne plošče so koda: urejaš `deploy/compose/grafana/generate_dashboards.py`, ki JSON zapiše za compose in v chart (`files/grafana/dashboards`). Podatki Prometheusa in Lokija so v `emptyDir`, zato ob ponovni namestitvi poda izginejo.

## Kako deluje

- **Konfiguracija**: `services.<ime>.config` postane `config.yaml` v ConfigMap; storitev ga prebere prek `CONFIG_FILE`. Sprememba konfiguracije samodejno znova zažene pode.
- **Migracije**: init container `migrate` pred vsakim zagonom požene `alembic upgrade head` in se ponavlja, dokler baza ni dosegljiva.
- **Health checks**: `startupProbe` in `livenessProbe` kličeta `/health/live`, `readinessProbe` pa `/health/ready`. Pod, ki ne doseže baze, NATS ali bloba, ne dobiva prometa.
- **Baza na storitev**: en strežnik Postgres, vsaka storitev ima svojo bazo in vlogo.
- **Dostop od zunaj**: javna je samo storitev `ui`; nginx posreduje `/api`. Ostale storitve so dosegljive le znotraj gruče.
- **Varnost podov**: brez roota, brez dodatnih pravic (capabilities) in brez žetona za Kubernetes API.
