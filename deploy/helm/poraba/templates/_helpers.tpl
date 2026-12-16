{{/* Labels of one component. Call with (dict "root" $ "name" "processing"). */}}
{{- define "poraba.selector" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
{{- end }}

{{- define "poraba.labels" -}}
{{ include "poraba.selector" . }}
app.kubernetes.io/part-of: poraba-obcin
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
helm.sh/chart: {{ .root.Chart.Name }}-{{ .root.Chart.Version }}
{{- end }}

{{- define "poraba.image" -}}
{{ .root.Values.image.registry }}/{{ .name }}:{{ required "image.tag is required, e.g. --set image.tag=<git sha>" .root.Values.image.tag }}
{{- end }}

{{- define "poraba.secretName" -}}
{{ .Values.secrets.existingSecret | default "poraba-secrets" }}
{{- end }}

{{- define "poraba.postgresHost" -}}
{{- if .Values.postgres.enabled -}}
postgres
{{- else -}}
{{ required "postgres.host is required when postgres.enabled is false" .Values.postgres.host }}
{{- end -}}
{{- end }}

{{/* No Linux capabilities and no way to gain more privileges. */}}
{{- define "poraba.containerSecurity" -}}
allowPrivilegeEscalation: false
capabilities:
  drop: [ALL]
{{- end }}

{{- define "poraba.volumeClaim" -}}
accessModes: [ReadWriteOnce]
{{- with .storageClass }}
storageClassName: {{ . }}
{{- end }}
resources:
  requests:
    storage: {{ .storage }}
{{- end }}
