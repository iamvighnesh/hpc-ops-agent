#!/usr/bin/env bash
# Print one version's GitHub release notes: its section of CHANGELOG.md, how to install it,
# and a link to the changes since the version before it. Fails when the section is missing.
#
# Usage: release-notes.sh TAG
#   TAG  v and the version, for example v0.17.0
set -euo pipefail

CHANGELOG="$(cd "$(dirname "$0")/.." && pwd)/CHANGELOG.md"
TAG="${1:?usage: release-notes.sh TAG}"
SOURCE=https://github.com/iamvighnesh/hpc-ops-agent
version="${TAG#v}"

# The lines between this version's heading and the next one, without blank lines at the ends.
notes="$(awk -v version="$version" '
  /^## / { found = ($2 == version); next }
  found && (started || NF) { started = 1; print }
' "$CHANGELOG")"
if [ -z "$notes" ]; then
  echo "release-notes.sh: CHANGELOG.md has no notes under '## $version'" >&2
  exit 1
fi
# The newest version comes first, so the one before this is the next heading down.
previous="$(awk -v version="$version" '
  /^## / && found { print $2; exit }
  /^## / { found = ($2 == version) }
' "$CHANGELOG")"

cat <<EOF
$notes

### Install

\`\`\`bash
helm upgrade --install hpc-ops-agent oci://ghcr.io/iamvighnesh/charts/hpc-ops-agent \\
  --version $version --namespace hpc-ops --create-namespace
\`\`\`

The image is \`ghcr.io/iamvighnesh/hpc-ops-agent:$version\`. The [deployment guide]($SOURCE/blob/$TAG/docs/deployment.md) covers sign-in, secrets and connecting clusters.
EOF
if [ -n "$previous" ]; then
  printf '\n**All changes:** [v%s to %s](%s/compare/v%s...%s)\n' "$previous" "$TAG" "$SOURCE" "$previous" "$TAG"
fi
