#!/usr/bin/env bash
# Audit the API's locked runtime dependencies (uv.lock, no dev group) for known vulnerabilities
# (M5 S7, NFR-Security). Run from services/api; CI job `dependency-audit` runs it.
#
# An advisory with no fixed release yet is ignored explicitly in pip-audit-ignore.txt, one per
# line: `<ID>  # <package>: <why it doesn't apply or why we wait>, <YYYY-MM-DD>`. Revisit each
# entry when a fix ships; never ignore one that has a fix: upgrade instead (`uv lock -P <pkg>`).
set -euo pipefail
cd "$(dirname "$0")/.."

requirements=$(mktemp)
trap 'rm -f "$requirements"' EXIT
uv export --frozen --no-dev --no-emit-project --format requirements-txt -o "$requirements" >/dev/null

ignores=()
while read -r id _; do
  [[ -z "$id" || "$id" == \#* ]] && continue
  ignores+=(--ignore-vuln "$id")
done < pip-audit-ignore.txt

# Pinned to one release, like every other tool in CI; bump it on purpose (pypi.org/project/pip-audit).
uvx --from 'pip-audit==2.10.1' pip-audit --requirement "$requirements" --require-hashes \
  --disable-pip --progress-spinner off "${ignores[@]}"
