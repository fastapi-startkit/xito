#!/bin/bash
# Installs the pinned Codon release into .codon/ (nothing outside the project).
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=0.20.9
if [ ! -x .codon/bin/codon ]; then
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  curl -fsSL -o "$tmp/codon.tar.gz" \
    "https://github.com/exaloop/codon/releases/download/v$VERSION/codon-darwin-arm64.tar.gz"
  mkdir "$tmp/out"
  tar -xzf "$tmp/codon.tar.gz" -C "$tmp/out" --strip-components 1
  rm -rf .codon
  mv "$tmp/out" .codon
fi
found=$(.codon/bin/codon --version)
if [ "$found" != "$VERSION" ]; then
  echo "expected Codon $VERSION, found: $found" >&2
  exit 1
fi
echo "Codon $found ready"
