### Cross-Framework Benchmark Results

Real HTTP/1.1 keep-alive load test of `renus` vs other Python web frameworks. Each framework serves the same routes and is hammered single-process with the bundled stdlib load tester.

- Python: 3.12.16
- Concurrency: 64 keep-alive connections
- Duration: 60.0s per endpoint

> These are **relative** numbers for a single machine/run. Absolute throughput is machine-dependent; rerun and take the median before drawing conclusions.

#### `plain` (`/plain`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 22,996 | 2.74 | 2.83 | 5.17 | 11.73 |
| renus | 22,797 | 2.73 | 3.32 | 4.33 | 13.29 |
| blacksheep | 22,415 | 2.84 | 3.25 | 4.18 | 19.44 |
| robyn | 17,968 | 3.47 | 3.59 | 4.95 | 26.93 |
| sanic | 17,766 | 3.59 | 3.77 | 5.89 | 23.24 |
| litestar | 13,008 | 4.85 | 5.01 | 8.03 | 21.21 |
| fastapi | 10,159 | 6.31 | 6.50 | 9.31 | 19.67 |

#### `json` (`/json`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| renus | 22,717 | 2.81 | 3.26 | 4.14 | 9.50 |
| pur_uvicorn | 22,651 | 2.75 | 3.19 | 4.49 | 12.37 |
| blacksheep | 20,364 | 3.11 | 3.29 | 4.27 | 21.59 |
| robyn | 17,866 | 3.48 | 3.60 | 4.78 | 32.36 |
| sanic | 16,434 | 3.87 | 4.03 | 6.01 | 25.02 |
| litestar | 12,663 | 5.03 | 5.19 | 8.12 | 22.50 |
| fastapi | 9,247 | 6.85 | 7.06 | 10.49 | 20.07 |

#### `user` (`/user/alice`)

| Framework | req/s | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |
|-----------|------:|---------:|---------:|---------:|---------:|
| pur_uvicorn | 22,664 | 2.73 | 3.31 | 5.12 | 15.25 |
| renus | 22,595 | 2.78 | 3.07 | 4.22 | 11.88 |
| blacksheep | 20,350 | 3.10 | 3.27 | 6.47 | 23.24 |
| sanic | 16,345 | 3.89 | 4.06 | 5.21 | 25.01 |
| robyn | 12,650 | 4.95 | 5.06 | 5.99 | 31.60 |
| litestar | 11,167 | 5.69 | 5.86 | 9.02 | 23.43 |
| fastapi | 6,964 | 8.16 | 11.23 | 12.77 | 24.01 |
