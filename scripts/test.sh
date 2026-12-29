#!/bin/bash
# Builds and runs every test. Exits non-zero if anything fails.
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
failed=0
pids=()
# Compile in parallel, then run one at a time because some tests measure time.
# Release builds: they are what ships, and what the end-to-end tests use.
for src in tests/*.codon examples/*.py; do
  [ -s "$src" ] || continue
  .codon/bin/codon build -release -o "build/$(basename "${src%.*}")" "$src" & pids+=($!)
done
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
[ $failed = 0 ] || { echo "FAIL build"; exit 1; }
for t in tests/*_test.codon; do
  name=$(basename "$t" .codon)
  if "build/$name"; then echo "PASS $name"; else echo "FAIL $name"; failed=1; fi
done
python3 -I tests/packages_test.py || failed=1
python3 -I tests/e2e_test.py || failed=1
exit $failed
