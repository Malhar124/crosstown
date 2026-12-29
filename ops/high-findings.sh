#!/bin/bash
# Stops with an error if a CodeQL result file has a High or Critical finding: a security severity of 7.0 or more.
set -euo pipefail
found=$(jq -r '.runs[] | ([.tool.driver, .tool.extensions[]?] | map(.rules // []) | add
    | map({(.id): (.properties["security-severity"] // "0" | tonumber)}) | add // {}) as $severity
  | .results[] | select(($severity[.ruleId] // 0) >= 7)
  | "\(.ruleId) \(.locations[0].physicalLocation | "\(.artifactLocation.uri):\(.region.startLine)")"' "$@")
[ -z "$found" ] || { echo "$found"; exit 1; }
