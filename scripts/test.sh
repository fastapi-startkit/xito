#!/bin/bash
# Builds and runs every test. Exits non-zero if anything fails.
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
unit=(app_test.py handlers_test.py loop_test.py parser_test.py)  # Codon compiles these; Python runs the others
failed=0
pids=()
# Compile in parallel, then run one at a time because some tests measure time.
# Release builds: they are what ships, and what the end-to-end tests use.
for src in "${unit[@]/#/tests/}" tests/hello.py tests/*_fixture.py examples/todo.py; do
  .codon/bin/codon build -release -o "build/$(basename "${src%.*}")" "$src" & pids+=($!)
done
python3 -m xito_cli build -o build/xitoapi_app tests/xitoapi_app/app.py & pids+=($!)
python3 -m xito_cli build examples/shop.py & pids+=($!)
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
[ $failed = 0 ] || { echo "FAIL build"; exit 1; }
for t in "${unit[@]}"; do
  name=${t%.py}
  if "build/$name"; then echo "PASS $name"; else echo "FAIL $name"; failed=1; fi
done
for t in rewrite_test e2e_test xitoapi_test; do python3 -I tests/$t.py || failed=1; done
exit $failed
