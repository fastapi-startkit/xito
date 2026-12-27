"""Starts each server, checks they agree, then measures them in turn."""
import json
import os
import pathlib
import statistics
import subprocess
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNS, SECONDS, CONNECTIONS = 3, 3, 64
BODY = json.dumps({"id": 7, "name": "Ada", "tags": ["a", "b", "c"], "score": 1.5,
                   "nested": {"ok": True, "none": None, "text": "hello world " * 5}})
CORES = os.cpu_count()
ROUTES = {"GET /": ("/", None), "GET /items/7": ("/items/7", None), "POST /echo": ("/echo", BODY)}
AXUM = str(ROOT / "build/axum/release/axum-baseline")
CODON = str(ROOT / "build/app")
SERVERS = {
    "codon": [CODON, "18081", "1"],
    "starlette": [str(ROOT / "bench/.venv/bin/uvicorn"), "--app-dir", str(ROOT / "bench"),
                  "baseline:app", "--port", "18082", "--workers", "1", "--loop", "uvloop",
                  "--http", "httptools", "--no-access-log", "--log-level", "warning"],
    "axum": [AXUM, "18083", "1"],
    "codon-all-cores": [CODON, "18084", str(CORES)],
    "axum-all-cores": [AXUM, "18085", str(CORES)],
}
PORTS = dict(zip(SERVERS, range(18081, 18086)))


def url(server, path):
    return f"http://127.0.0.1:{PORTS[server]}{path}"


def fetch(server, path, body):
    req = urllib.request.Request(url(server, path), data=body and body.encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.headers["content-type"], json.load(r)


def load(server, path, body, seconds):
    cmd = ["oha", "--no-tui", "--output-format", "json", "-z", f"{seconds}s", "-c", str(CONNECTIONS)]
    if body:
        cmd += ["-m", "POST", "-T", "application/json", "-d", body]
    d = json.loads(subprocess.check_output(cmd + [url(server, path)]))
    assert set(d["statusCodeDistribution"]) == {"200"}, d["statusCodeDistribution"]
    # oha aborts the requests still in flight when time is up
    errors = {k: v for k, v in d["errorDistribution"].items() if "deadline" not in k}
    assert not errors, errors
    return d["summary"]["requestsPerSec"], d["latencyPercentiles"]["p99"] * 1000


procs = [subprocess.Popen(cmd, stdout=subprocess.DEVNULL) for cmd in SERVERS.values()]
try:
    time.sleep(2)
    assert all(p.poll() is None for p in procs), "a server failed to start"
    print(f"{RUNS} alternating runs of {SECONDS} s, {CONNECTIONS} connections; medians (range)\n")
    print("| Route | Server | Requests/s | p99 ms | Vs one-core Codon |")
    print("|---|---|---|---|---|")
    single = ["codon", "starlette", "axum"]
    # Only the CPU-heavy route shows scaling: on the others oha is the limit.
    multi = ["codon", "axum", "codon-all-cores", "axum-all-cores"]
    plan = [(route, *what, single) for route, what in ROUTES.items()]
    plan.append(("GET /work/100000", "/work/100000", None, multi))
    for route, path, body, names in plan:
        answers = [fetch(n, path, body) for n in names]
        assert all(a == answers[0] for a in answers), answers
        results = {n: [] for n in names}
        for n in names:
            load(n, path, body, 1)  # warm-up
        for _ in range(RUNS):
            for n in names:
                results[n].append(load(n, path, body, SECONDS))
        ours = statistics.median(r[0] for r in results["codon"])
        for n in names:
            rps = [r[0] for r in results[n]]
            p99 = statistics.median(r[1] for r in results[n])
            mid = statistics.median(rps)
            print(f"| {route} | {n} | {mid:,.0f} ({min(rps):,.0f}-{max(rps):,.0f}) | {p99:.2f} "
                  f"| {mid / ours:.2f}x |", flush=True)
finally:
    for p in procs:
        p.kill()
