### Cross-Framework Benchmark Results

Real HTTP/1.1 keep-alive load test of `renus` vs other Python web frameworks. Each framework serves the same routes and is hammered single-process with the bundled stdlib load tester.

- Python: 3.12.16
- Concurrency: 64 keep-alive connections
- Duration: 60.0s per endpoint

> These are **relative** numbers for a single machine/run. Absolute throughput is machine-dependent; rerun and take the median before drawing conclusions.

#### `plain` (`/plain`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 31,539 | 1.99 | 2.05 | 3.10 | 10.39 |
| renus | 31,248 | 2.03 | 2.14 | 2.90 | 10.70 |
| robyn | 30,015 | 2.03 | 2.44 | 2.85 | 29.51 |
| blacksheep | 29,856 | 2.10 | 2.20 | 2.94 | 26.53 |
| sanic | 28,933 | 2.22 | 2.37 | 3.12 | 29.37 |
| litestar | 23,121 | 2.75 | 2.90 | 4.50 | 19.67 |
| fastapi | 17,108 | 3.67 | 3.94 | 5.71 | 17.88 |

#### `json` (`/json`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 31,305 | 2.01 | 2.08 | 3.08 | 11.75 |
| renus | 30,983 | 2.04 | 2.12 | 2.91 | 7.80 |
| blacksheep | 30,008 | 2.08 | 2.47 | 2.97 | 23.60 |
| robyn | 29,447 | 2.09 | 2.19 | 3.11 | 31.54 |
| sanic | 27,962 | 2.29 | 2.39 | 3.83 | 25.86 |
| litestar | 22,791 | 2.81 | 2.94 | 4.10 | 18.73 |
| fastapi | 15,246 | 3.98 | 5.66 | 6.12 | 18.14 |

#### `user` (`/user/alice`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 31,106 | 2.02 | 2.09 | 2.95 | 24.31 |
| renus | 30,734 | 2.06 | 2.23 | 2.79 | 9.99 |
| blacksheep | 30,449 | 2.05 | 2.42 | 2.99 | 23.89 |
| sanic | 27,779 | 2.29 | 2.40 | 4.04 | 35.08 |
| robyn | 20,789 | 2.98 | 3.06 | 4.98 | 35.13 |
| litestar | 19,273 | 3.29 | 3.55 | 5.37 | 22.98 |
| fastapi | 13,618 | 4.55 | 5.53 | 6.55 | 22.90 |
