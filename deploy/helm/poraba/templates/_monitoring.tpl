{{/*
Configuration of the monitoring stack (templates/monitoring.yaml). Kubernetes versions of the
files in deploy/compose: targets come from the Kubernetes API instead of Docker.
*/}}

{{/* Scrapes every pod of this namespace annotated with prometheus.io/scrape: "true". */}}
{{- define "poraba.prometheusConfig" -}}
global:
  scrape_interval: 10s
  evaluation_interval: 10s

scrape_configs:
  - job_name: services
    # Our metrics already carry `service`; keep it instead of duplicating it as exported_service.
    honor_labels: true
    kubernetes_sd_configs:
      - role: pod
        namespaces:
          names: [{{ .Release.Namespace }}]
    relabel_configs:
      - source_labels: [__meta_kubernetes_pod_annotation_prometheus_io_scrape]
        regex: "true"
        action: keep
      - source_labels: [__meta_kubernetes_pod_phase]
        regex: Running
        action: keep
      - source_labels: [__meta_kubernetes_pod_container_init]
        regex: "true"
        action: drop
      - source_labels: [__meta_kubernetes_pod_ip, __meta_kubernetes_pod_annotation_prometheus_io_port]
        separator: ":"
        target_label: __address__
      - source_labels: [__meta_kubernetes_pod_annotation_prometheus_io_path]
        regex: (.+)
        target_label: __metrics_path__
      - source_labels: [__meta_kubernetes_pod_label_app_kubernetes_io_name]
        target_label: service
      - source_labels: [__meta_kubernetes_pod_name]
        target_label: pod

  - job_name: prometheus
    static_configs:
      - targets: ["localhost:9090"]
{{- end }}

{{/* Logs of every container in this namespace, labelled like in compose. */}}
{{- define "poraba.alloyConfig" -}}
// Our services log JSON; query in Grafana with e.g. {service="processing"} | json | level="error"

discovery.kubernetes "pods" {
  role = "pod"
  namespaces {
    names = ["{{ .Release.Namespace }}"]
  }
}

discovery.relabel "pods" {
  targets = discovery.kubernetes.pods.targets

  rule {
    source_labels = ["__meta_kubernetes_pod_label_app_kubernetes_io_name"]
    target_label  = "service"
  }
  rule {
    target_label = "project"
    replacement  = "poraba-obcin"
  }
  rule {
    source_labels = ["__meta_kubernetes_pod_name"]
    target_label  = "pod"
  }
  rule {
    source_labels = ["__meta_kubernetes_pod_container_name"]
    target_label  = "container"
  }
}

loki.source.kubernetes "pods" {
  targets    = discovery.relabel.pods.output
  forward_to = [loki.write.local.receiver]
}

loki.write "local" {
  endpoint {
    url = "http://loki:3100/loki/api/v1/push"
  }
}
{{- end }}

{{/* Datasources, dashboard folder and alerts, as in deploy/compose/grafana/provisioning. */}}
{{- define "poraba.grafanaProvisioning" -}}
datasources.yml: |
  apiVersion: 1
  datasources:
    - name: Prometheus
      uid: prometheus
      type: prometheus
      access: proxy
      url: http://prometheus:9090
      isDefault: true
    - name: Loki
      uid: loki
      type: loki
      access: proxy
      url: http://loki:3100
dashboards.yml: |
  apiVersion: 1
  providers:
    - name: poraba-obcin
      folder: Poraba občin
      type: file
      disableDeletion: true
      allowUiUpdates: true # edits in the UI are lost on restart: change generate_dashboards.py
      updateIntervalSeconds: 30
      options:
        path: /var/lib/grafana/dashboards
log-alerts.json: |
  {{- .Files.Get "files/grafana/alerting/log-alerts.json" | nindent 2 }}
{{- end }}
