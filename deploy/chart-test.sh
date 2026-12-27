#!/usr/bin/env bash
# Check that the chart and the agent have one version and that it has release notes, lint the
# Helm chart, render it with sign-in off and with everything on, and check that it refuses
# settings that would install but not work. Needs only helm.
set -euo pipefail

CHART="$(cd "$(dirname "$0")" && pwd)/chart"
AGENT="$CHART/../../agent/pyproject.toml"
SIGN_IN="auth.issuer=https://idp.example.com,auth.clientId=web,auth.audience=api"
DATABASE="postgresql://hpcops@db.example.com:5432/hpcops?sslmode=verify-full"

render() { helm template test "$CHART" --namespace hpc-ops "$@"; }

# refuses MESSAGE ARGS... passes when rendering fails with MESSAGE.
refuses() {
  local message="$1" output
  shift
  if output="$(render "$@" 2>&1)"; then
    echo "FAIL rendered, but should refuse: $message" >&2
    exit 1
  fi
  grep -qF -- "$message" <<<"$output" || { echo "FAIL expected '$message', got: $output" >&2; exit 1; }
  echo "ok   refuses: $message"
}

chart_version="$(awk '$1 == "version:" {print $2}' "$CHART/Chart.yaml")"
app_version="$(awk '$1 == "appVersion:" {gsub(/"/, "", $2); print $2}' "$CHART/Chart.yaml")"
agent_version="$(awk -F'"' '/^version = / {print $2; exit}' "$AGENT")"
if [ "$chart_version" != "$agent_version" ] || [ "$app_version" != "$agent_version" ]; then
  echo "FAIL agent $agent_version, chart $chart_version and appVersion $app_version must match" >&2
  exit 1
fi
echo "ok   one version: $agent_version"
bash "$CHART/../release-notes.sh" "v$agent_version" >/dev/null
echo "ok   release notes for $agent_version"

helm lint --strict "$CHART"

off="$(render)"
grep -q -- '--host=127.0.0.1' <<<"$off" || { echo "FAIL sign-in off must listen on loopback" >&2; exit 1; }
if grep -qE '^kind: (Service|Ingress)$' <<<"$off"; then
  echo "FAIL sign-in off must not expose the app" >&2
  exit 1
fi
echo "ok   sign-in off: loopback only, no Service"

on="$(render --set "$SIGN_IN" --set "database.url=$DATABASE" --set replicas=2 \
  --set database.passwordSecret.name=db,database.caSecret.name=db-ca \
  --set userKeySecret.name=user-key,model.apiKeySecret.name=model,kubeconfigSecret=kubeconfigs \
  --set ingress.enabled=true,ingress.host=hpcops.example.com,ingress.tlsSecretName=tls)"
for kind in Service Ingress; do
  grep -q "^kind: $kind\$" <<<"$on" || { echo "FAIL sign-in on renders no $kind" >&2; exit 1; }
done
echo "ok   sign-in on: Service and Ingress"

metrics="$(render --set 'clusters[0].name=train,clusters[0].backend=kube' \
  --set 'clusters[0].prometheus.url=https://prometheus.example.com' \
  --set 'clusters[0].prometheus.spotEvictions=true' \
  --set 'clusters[0].prometheus.labels.cluster=train' --set prometheusTokenSecret=prometheus)"
for want in "url: https://prometheus.example.com" "spotEvictions: true" "mountPath: /etc/hpc-ops/prometheus-tokens"; do
  grep -qF -- "$want" <<<"$metrics" || { echo "FAIL prometheus settings render no '$want'" >&2; exit 1; }
done
echo "ok   Prometheus address, tokens and spot evictions"

costs="$(render --set 'clusters[0].name=train,clusters[0].backend=kube' \
  --set 'clusters[0].opencost.url=https://opencost.example.com' \
  --set 'clusters[0].opencost.cluster=train' --set opencostTokenSecret=opencost)"
for want in "url: https://opencost.example.com" "mountPath: /etc/hpc-ops/opencost-tokens"; do
  grep -qF -- "$want" <<<"$costs" || { echo "FAIL opencost settings render no '$want'" >&2; exit 1; }
done
echo "ok   OpenCost address and tokens"

refuses "needs auth.issuer, auth.clientId and auth.audience" --set auth.issuer=https://idp.example.com
refuses "ingress needs sign-in" --set ingress.enabled=true,ingress.host=hpcops.example.com
refuses "ingress.enabled needs ingress.host" --set "$SIGN_IN" --set ingress.enabled=true
refuses "more than one replica needs database.url" --set replicas=2
refuses "needs userKeySecret.name" --set "$SIGN_IN" --set "database.url=$DATABASE"
refuses "must not hold the password" --set "database.url=postgresql://hpcops:secret@db.example.com/hpcops"
refuses "replica" --set replica=2
