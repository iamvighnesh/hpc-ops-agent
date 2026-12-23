#!/usr/bin/env bash
# Publish one release: the image for amd64 and arm64, then the Helm chart that installs it.
# .github/workflows/release.yml runs it when a version tag is pushed. Needs docker with
# buildx, helm, and a login to the registry for both.
#
# Usage: release.sh TAG
#   TAG  v and the chart's version, for example v0.14.0
#
# REGISTRY (default ghcr.io/iamvighnesh) gets hpc-ops-agent:VERSION and
# charts/hpc-ops-agent:VERSION. A version that is already there is not replaced.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG="${1:?usage: release.sh TAG}"
REGISTRY="${REGISTRY:-ghcr.io/iamvighnesh}"
PLATFORMS="${PLATFORMS:-linux/amd64 linux/arm64}"
SOURCE=https://github.com/iamvighnesh/hpc-ops-agent
IMAGE="$REGISTRY/hpc-ops-agent"
CHARTS="oci://$REGISTRY/charts"

log() { printf '==> %s\n' "$*"; }
fail() { printf 'release.sh: %s\n' "$*" >&2; exit 1; }

version="$(awk '$1 == "version:" {print $2}' "$ROOT/deploy/chart/Chart.yaml")"
[ "$TAG" = "v$version" ] || fail "tag $TAG does not match chart version $version"
# The chart goes last, so its presence means that the whole release went out. A run that
# failed halfway can be started again.
if missing="$(helm show chart "$CHARTS/hpc-ops-agent" --version "$version" 2>&1)"; then
  fail "$version is already published; bump the version instead"
fi
log "$version is not published yet: ${missing##*$'\n'}"

work="$(mktemp -d)"
container=""
cleanup() {
  [ -z "$container" ] || docker rm -f "$container" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

commit="$(git -C "$ROOT" rev-parse --short HEAD)"
build() {
  docker buildx build --build-arg GIT_COMMIT="$commit" \
    --label "org.opencontainers.image.version=$version" "$@" "$ROOT"
}

# Starts the image as the chart does and waits for a fleet sweep of the built-in simulated
# cluster, which needs the API and the MCP server to work on this platform.
smoke() {
  local fetch='import sys, urllib.request as r; print(r.urlopen("http://127.0.0.1:8000" + sys.argv[1], timeout=20).read().decode())'
  container="$(docker run -d --platform "$1" --read-only --tmpfs /tmp --tmpfs /data:uid=65532,gid=65532 "$2")"
  for _ in $(seq 1 60); do
    if docker exec "$container" python -IS -c "$fetch" /api/fleet 2>/dev/null | grep -q '"failed":\[\]'; then
      docker exec "$container" python -IS -c "$fetch" / | grep -q '<title>HPCOps</title>' || break
      docker rm -f "$container" >/dev/null
      container=""
      return
    fi
    sleep 2
  done
  docker logs "$container" >&2
  fail "the $1 image does not answer"
}

for platform in $PLATFORMS; do
  log "building and starting $version for $platform"
  build --platform "$platform" --load --provenance=false -t "hpc-ops-agent:release-${platform##*/}"
  smoke "$platform" "hpc-ops-agent:release-${platform##*/}"
done

log "publishing $IMAGE:$version"
# The same layers again, from the build cache. The registry's page for a multi-platform
# image reads the index annotations, not the labels.
build --platform "${PLATFORMS// /,}" --push -t "$IMAGE:$version" \
  --annotation "index:org.opencontainers.image.source=$SOURCE" \
  --annotation "index:org.opencontainers.image.description=Read-only AI agent for Kubernetes HPC and GPU clusters" \
  --annotation "index:org.opencontainers.image.licenses=MIT"

log "publishing $CHARTS/hpc-ops-agent:$version"
helm package "$ROOT/deploy/chart" --destination "$work"
helm push "$work/hpc-ops-agent-$version.tgz" "$CHARTS"
log "published $version from $commit"
