#!/usr/bin/env bash
# Lint the Helm chart, render it with sign-in off and with everything on, and check that
# it refuses settings that would install but not work. Needs only helm.
set -euo pipefail

CHART="$(cd "$(dirname "$0")" && pwd)/chart"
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

refuses "needs auth.issuer, auth.clientId and auth.audience" --set auth.issuer=https://idp.example.com
refuses "ingress needs sign-in" --set ingress.enabled=true,ingress.host=hpcops.example.com
refuses "ingress.enabled needs ingress.host" --set "$SIGN_IN" --set ingress.enabled=true
refuses "more than one replica needs database.url" --set replicas=2
refuses "needs userKeySecret.name" --set "$SIGN_IN" --set "database.url=$DATABASE"
refuses "must not hold the password" --set "database.url=postgresql://hpcops:secret@db.example.com/hpcops"
refuses "replica" --set replica=2
