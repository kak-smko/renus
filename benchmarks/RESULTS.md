### Cross-Framework Benchmark Results

Real HTTP/1.1 keep-alive load test of `renus` vs other Python web frameworks. Each framework serves the same routes and is hammered single-process with the bundled stdlib load tester.

- Python: 3.12.16
- Concurrency: 64 keep-alive connections
- Duration: 60.0s per endpoint

> These are **relative** numbers for a single machine/run. Absolute throughput is machine-dependent; rerun and take the median before drawing conclusions.

#### `plain` (`/plain`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| robyn | 67,184 | 0.95 | 0.97 | 1.16 | 5.91 |
| pur_uvicorn | 63,873 | 1.08 | 1.13 | 1.40 | 2.93 |
| renus | 55,234 | 1.24 | 1.31 | 1.54 | 2.98 |
| blacksheep | 53,913 | 1.27 | 1.33 | 1.62 | 4.34 |
| sanic | 37,468 | 1.82 | 1.92 | 2.23 | 11.20 |
| litestar | 27,288 | 2.51 | 2.65 | 2.90 | 9.27 |
| fastapi | 19,110 | 3.53 | 3.79 | 4.04 | 8.95 |

#### `json` (`/json`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| robyn | 68,596 | 0.93 | 0.95 | 1.17 | 6.13 |
| pur_uvicorn | 57,633 | 1.19 | 1.25 | 1.49 | 6.26 |
| renus | 53,135 | 1.29 | 1.35 | 1.61 | 3.56 |
| blacksheep | 46,301 | 1.48 | 1.54 | 1.82 | 6.78 |
| sanic | 35,404 | 1.89 | 2.24 | 2.36 | 13.12 |
| litestar | 26,327 | 2.60 | 2.75 | 3.04 | 5.80 |
| fastapi | 17,416 | 3.92 | 4.16 | 4.35 | 10.56 |

#### `user` (`/user/alice`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 54,989 | 1.25 | 1.31 | 1.57 | 2.71 |
| renus | 50,951 | 1.34 | 1.41 | 1.71 | 3.23 |
| blacksheep | 46,371 | 1.47 | 1.54 | 1.86 | 4.50 |
| robyn | 45,068 | 1.39 | 1.43 | 2.04 | 7.46 |
| sanic | 35,165 | 1.92 | 2.21 | 2.35 | 7.47 |
| litestar | 23,066 | 2.97 | 3.12 | 3.38 | 11.45 |
| fastapi | 14,951 | 4.39 | 4.87 | 5.09 | 10.84 |
