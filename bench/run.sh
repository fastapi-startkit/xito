#!/bin/bash
# Compares this framework with Starlette (Uvicorn) and Axum (Tokio).
# Needs uv, cargo and oha. Takes about two and a half minutes; keep the machine idle.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
if [ ! -x bench/.venv/bin/uvicorn ]; then
  uv venv -q --no-project bench/.venv
  uv pip install -q --python bench/.venv/bin/python starlette uvicorn uvloop httptools
fi
.codon/bin/codon build -release -o build/app bench/app.codon
CARGO_TARGET_DIR=build/axum cargo build -q --release --manifest-path bench/axum/Cargo.toml

echo "macOS $(sw_vers -productVersion), $(sysctl -n machdep.cpu.brand_string), $(oha --version)"
echo "Codon $(.codon/bin/codon --version), $(bench/.venv/bin/python --version), $(rustc --version)"
uv pip list -q --python bench/.venv/bin/python | grep -E '^(starlette|uvicorn|uvloop|httptools) ' | xargs
grep -A1 -E '^name = "(axum|hyper|tokio)"' bench/axum/Cargo.lock | grep -v '^--' | cut -d'"' -f2 | xargs
exec python3 -I bench/compare.py
