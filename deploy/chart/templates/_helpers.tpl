{{- define "hpc-ops.fullname" -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "hpc-ops.selectorLabels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "hpc-ops.labels" -}}
{{ include "hpc-ops.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "hpc-ops.serviceAccountName" -}}
{{- default (include "hpc-ops.fullname" .) .Values.serviceAccount.name -}}
{{- end -}}

{{/* A cluster-scoped name, so two releases in different namespaces do not collide. */}}
{{- define "hpc-ops.clusterRoleName" -}}
{{- printf "%s-%s-read" .Release.Namespace (include "hpc-ops.fullname" .) -}}
{{- end -}}

{{/* Settings that would install but not work, or not safely. Better to stop here. */}}
{{- define "hpc-ops.validate" -}}
{{- $auth := .Values.auth -}}
{{- if and (or $auth.issuer $auth.clientId $auth.audience) (not (and $auth.issuer $auth.clientId $auth.audience)) -}}
{{- fail "sign-in needs auth.issuer, auth.clientId and auth.audience together" -}}
{{- end -}}
{{- if and .Values.ingress.enabled (not $auth.issuer) -}}
{{- fail "ingress needs sign-in: set auth.issuer, auth.clientId and auth.audience, or use kubectl port-forward" -}}
{{- end -}}
{{- if and .Values.ingress.enabled (not .Values.ingress.host) -}}
{{- fail "ingress.enabled needs ingress.host" -}}
{{- end -}}
{{- if and (gt (int .Values.replicas) 1) (not .Values.database.url) -}}
{{- fail "more than one replica needs database.url, or each replica would keep its own runs" -}}
{{- end -}}
{{- if and $auth.issuer .Values.database.url (not .Values.userKeySecret.name) -}}
{{- fail "sign-in with a database needs userKeySecret.name, or user ids would change with every restart" -}}
{{- end -}}
{{- if regexMatch "://[^/@]*:[^/@]*@|[?&]password=" .Values.database.url -}}
{{- fail "database.url must not hold the password; put it in a Secret and name it in database.passwordSecret" -}}
{{- end -}}
{{- end -}}
