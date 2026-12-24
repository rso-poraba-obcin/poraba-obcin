{{/*
Routes of the API gateway (templates/gateway.yaml). Longer rules win, so `/` only gets what no
other route wants.

  /api/v1/payments     processing      public, the only public path of that service
  /api/                analytics-api   public
  /admin/<name>/       ingest, processing, analytics, reference: every endpoint, also /docs
                         GET   accounts `admin` and `reader`
                         other account `admin`
  /monitoring/         Grafana, which has its own login
  /                    ui
*/}}
{{- define "poraba.gatewayRoutes" -}}
{{- $g := .root.Values.gateway -}}
http:
  routers:
    ui:
      rule: PathPrefix(`/`)
      entryPoints: [websecure]
      middlewares: [headers, limit]
      service: ui
    api:
      rule: PathPrefix(`/api/`)
      entryPoints: [websecure]
      middlewares: [headers, limit, compress]
      service: analytics-api
    payments:
      rule: Path(`/api/v1/payments`)
      entryPoints: [websecure]
      middlewares: [headers, limit, compress]
      service: processing
    {{- if .root.Values.monitoring.enabled }}
    monitoring:
      rule: PathPrefix(`/monitoring/`) || Path(`/monitoring`)
      entryPoints: [websecure]
      middlewares: [headers, limit]
      service: grafana
    {{- end }}
    {{- range $path, $service := .admin }}
    admin-{{ $path }}:
      rule: PathPrefix(`/admin/{{ $path }}/`)
      entryPoints: [websecure]
      middlewares: [headers, limit-admin, admins, strip-admin]
      service: {{ $service }}
    admin-{{ $path }}-read:
      rule: PathPrefix(`/admin/{{ $path }}/`) && (Method(`GET`) || Method(`HEAD`))
      entryPoints: [websecure]
      middlewares: [headers, limit-admin, readers, strip-admin]
      service: {{ $service }}
    {{- end }}

  middlewares:
    headers:
      headers:
        contentTypeNosniff: true
        customFrameOptionsValue: SAMEORIGIN
        referrerPolicy: strict-origin-when-cross-origin
        {{- if $g.acme.enabled }}
        stsSeconds: 2592000
        {{- end }}
    compress:
      compress: {}
    # Requests per second of one client address; more get 429.
    limit:
      rateLimit: { average: {{ $g.rateLimit.average }}, burst: {{ $g.rateLimit.burst }} }
    limit-admin:   # lower, against guessing passwords
      rateLimit: { average: {{ $g.adminRateLimit.average }}, burst: {{ $g.adminRateLimit.burst }} }
    # The password is checked here and not passed on to the services.
    admins:
      basicAuth: { usersFile: /etc/gateway-accounts/admins, realm: Poraba obcin, removeHeader: true }
    readers:
      basicAuth: { usersFile: /etc/gateway-accounts/readers, realm: Poraba obcin, removeHeader: true }
    # Also sends X-Forwarded-Prefix, so that /docs of the services knows its public address.
    strip-admin:
      stripPrefix:
        prefixes:
          {{- range $path, $_ := .admin }}
          - /admin/{{ $path }}
          {{- end }}

  services:
    ui:
      loadBalancer:
        serversTransport: default
        servers: [{ url: "http://ui.{{ .dns }}:{{ .root.Values.ui.service.port }}" }]
    {{- range $name, $_ := .root.Values.services }}
    {{ $name }}:
      loadBalancer:
        serversTransport: default
        servers: [{ url: "http://{{ $name }}.{{ $.dns }}:8000" }]
    {{- end }}
    {{- if .root.Values.monitoring.enabled }}
    grafana:
      loadBalancer:
        serversTransport: default
        servers: [{ url: "http://grafana.{{ .dns }}:3000" }]
    {{- end }}

  serversTransports:
    default:
      forwardingTimeouts:
        dialTimeout: 3s
{{- end }}
