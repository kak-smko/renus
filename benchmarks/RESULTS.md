### Cross-Framework Benchmark Results

Real HTTP/1.1 keep-alive load test of `renus` vs other Python web frameworks. Each framework serves the same routes and is hammered single-process with the bundled stdlib load tester.

- Python: 3.12.16
- Concurrency: 64 keep-alive connections
- Duration: 60.0s per endpoint

> These are **relative** numbers for a single machine/run. Absolute throughput is machine-dependent; rerun and take the median before drawing conclusions.

#### `plain` (`/plain`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 23,305 | 2.71 | 2.80 | 3.97 | 10.75 |
| renus | 22,812 | 2.73 | 3.30 | 5.23 | 8.22 |
| blacksheep | 22,654 | 2.81 | 3.23 | 4.13 | 19.22 |
| robyn | 18,016 | 3.46 | 3.57 | 4.72 | 27.36 |
| sanic | 17,834 | 3.58 | 3.79 | 5.12 | 23.63 |
| litestar | 13,195 | 4.79 | 4.99 | 7.92 | 20.26 |
| fastapi | 10,113 | 6.33 | 6.52 | 9.64 | 19.81 |

#### `json` (`/json`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 23,031 | 2.73 | 3.18 | 4.52 | 12.62 |
| renus | 22,766 | 2.79 | 3.27 | 4.14 | 11.04 |
| blacksheep | 20,488 | 3.09 | 3.30 | 6.38 | 25.18 |
| robyn | 17,883 | 3.49 | 3.60 | 4.38 | 28.39 |
| sanic | 16,473 | 3.85 | 4.05 | 6.65 | 24.10 |
| litestar | 12,724 | 4.97 | 5.14 | 8.23 | 21.34 |
| fastapi | 9,204 | 6.90 | 7.13 | 10.14 | 21.78 |

#### `user` (`/user/alice`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 22,898 | 2.71 | 3.28 | 4.18 | 13.80 |
| renus | 22,704 | 2.77 | 3.16 | 4.38 | 10.94 |
| blacksheep | 20,392 | 3.09 | 3.30 | 5.67 | 24.57 |
| sanic | 16,321 | 3.88 | 4.09 | 6.68 | 25.13 |
| robyn | 12,591 | 4.96 | 5.09 | 7.35 | 30.55 |
| litestar | 11,284 | 5.62 | 5.84 | 9.01 | 22.14 |
| fastapi | 7,156 | 8.18 | 11.28 | 12.73 | 25.29 |
