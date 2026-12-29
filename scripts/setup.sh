#!/bin/bash
# Installs the pinned Codon release into .codon/ (nothing outside the project).
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(sed -n 's/^CODON = "\([0-9.]*\)".*/\1/p' xito_cli/__init__.py)
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) build=darwin-arm64 ;;
  Linux-x86_64) build=linux-x86_64 ;;
  Linux-aarch64) build=linux-aarch64 ;;
  *) echo "Xito does not support $(uname -s) on $(uname -m)" >&2; exit 1 ;;
esac
if [ ! -x .codon/bin/codon ]; then
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  curl -fsSL -o "$tmp/codon.tar.gz" \
    "https://github.com/exaloop/codon/releases/download/v$VERSION/codon-$build.tar.gz"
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
