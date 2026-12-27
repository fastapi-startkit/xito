# Benchmark results

Xito appears as `codon` in the tables.

## Full framework (2026-12-27)

The servers answer the same routes with identical JSON. Each uses one thread unless marked `all-cores` (11 workers or threads). Reproduce with `bench/run.sh` (about two and a half minutes).

- Apple M3 Pro, macOS 26.2, oha 1.16.0 with 64 keep-alive connections over loopback
- Codon 0.20.9
- Starlette 1.11.2, Uvicorn 0.58.0 (one worker, no access log), uvloop 0.24.0, httptools 0.9.0, Python 3.15.2
- Axum 0.8.9, Hyper 1.13.1, Tokio 1.55.0 (current-thread runtime for one core), Rust 1.100.1
- Median of three alternating 3 s runs after a 1 s warm-up; the range is in brackets

| Route | Server | Requests/s | p99 ms | Vs one-core Codon |
|---|---|---|---|---|
| GET / | codon | 159,278 (154,007-162,024) | 0.81 | 1.00x |
| GET / | starlette | 43,290 (41,907-43,744) | 2.92 | 0.27x |
| GET / | axum | 191,195 (188,036-194,304) | 0.57 | 1.20x |
| GET /items/7 | codon | 147,948 (124,326-156,806) | 0.95 | 1.00x |
| GET /items/7 | starlette | 42,457 (31,839-43,086) | 2.97 | 0.29x |
| GET /items/7 | axum | 188,537 (135,237-204,295) | 0.63 | 1.27x |
| POST /echo | codon | 132,912 (129,901-141,023) | 0.90 | 1.00x |
| POST /echo | starlette | 33,576 (33,476-33,808) | 3.74 | 0.25x |
| POST /echo | axum | 143,295 (140,452-154,839) | 0.96 | 1.08x |
| GET /work/100000 | codon | 3,814 (2,509-3,883) | 18.00 | 1.00x |
| GET /work/100000 | axum | 5,571 (4,975-5,653) | 19.44 | 1.46x |
| GET /work/100000 | codon-all-cores | 19,023 (16,871-20,689) | 16.43 | 4.99x |
| GET /work/100000 | axum-all-cores | 31,342 (28,759-31,343) | 4.77 | 8.22x |

**One core each.** Every route passes the target of 2x Starlette's throughput (3.5x to 4.0x) with no worse p99 latency. Axum is faster on every route: this framework reaches 78 to 93% of its throughput.

**All cores.** `/work/100000` runs a loop of 100,000 steps per request, so that the servers are the limit rather than oha. With 11 workers this framework handled 5.0x as many requests as with one. Axum gained 5.6x from 11 threads. Neither can reach 11x here: 6 of the 11 cores are slower efficiency cores, and oha needs CPU time too. With all cores, Axum handled 1.65x as many requests as this framework, with a much lower p99. Much of that gap is the loop itself, which already ran 1.46x faster in Rust on one core.

Limits of this test:

- oha ran on the same machine, which was in normal desktop use.
- On the small routes oha tops out near 200,000 requests/s, so they cannot show multi-core speed.
- The small handlers do almost no work. Slow handlers or databases would shrink the differences.
- Starlette was not measured with several workers.

## Bare server (gate before building the framework)

Three alternating 10 s runs after a 5 s warm-up, 64 connections. The Codon side did no parsing, routing or limits here, so this is a ceiling rather than a framework comparison.

```
macOS 26.2
Apple M3 Pro
oha 1.16.0
codon 0.20.9
httptools 0.9.0
starlette 1.11.2
uvicorn   0.58.0
uvloop    0.24.0
Python 3.15.2
codon      req/s [168852, 177948, 190797]  p99 ms [0.87, 0.74, 0.67]
starlette  req/s [43217, 44905, 43132]  p99 ms [3.09, 2.78, 2.98]
median: codon 177948 req/s, p99 0.74 ms; starlette 43217 req/s, p99 2.98 ms
throughput ratio 4.12x; gate: PASS
```
