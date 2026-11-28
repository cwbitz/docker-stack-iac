| Backend | eps | events | indexed | drain (s) | RSS (MiB) | disk/10k (MiB) | p95 top-sig (ms) | p95 IOC (ms) | p95 corr (ms) | query errors |
|---|---|---|---|---|---|---|---|---|---|---|
| elasticsearch | 200 | 39723 | 98.9% | 8 | 2140 | 7.6 | 8 | 7 | 6 | 0 |
| graylog | 200 | 30078 | 100.0% | 8 | 2875 | 76.9 | 24 | 24 | 22 | 0 |
| loki | 200 | 28580 | 100.0% | 11 | 560 | 5.2 | 46 | 40 | 47 | 0 |
| openobserve | 200 | 24895 | 100.0% | 6 | 362 | 210.0 | 11 | 9 | 9 | 0 |
| opensearch | 200 | 40242 | 98.9% | 6 | 2416 | 13.1 | 7 | 5 | 6 | 0 |
| quickwit | 200 | 26050 | 97.5% | 6 | 169 | 96.5 | 2 | 3 | 5 | 0 |
| victorialogs | 200 | 24771 | 100.0% | 6 | 481 | 0.8 | 3 | 4 | 3 | 0 |

Notes
-----
- Corpus: 2-3 minute synthetic runs at ~200 eps; see each JSON for the size.
- RSS = backend + shipper (+ Grafana where the profile runs it).
- OpenObserve numbers come from its native SQL/`_json` APIs; its disk figure is
  high because a 2-minute run leaves uncompacted WAL segments.
| loki | 200.0 | 30482 | 30482 | 100.00% | 8.5s | 43.8 / 46.2 ms | 597 MiB | 15.9 MiB | 5.2 MiB |
| victorialogs | 200.0 | 26504 | 26504 | 100.00% | 8.0s | 3.1 / 5.3 ms | 491 MiB | 2.0 MiB | 0.8 MiB |
| opensearch | 200.0 | 30041 | 29553 | 98.38% | 6.5s | 4.6 / 7.4 ms | 2318 MiB | 27.4 MiB | 9.1 MiB |
| elasticsearch | 200.0 | 43684 | 43205 | 98.90% | 8.1s | 6.2 / 8.6 ms | 2158 MiB | 32.2 MiB | 7.4 MiB |
| opensearch | 200.0 | 29647 | 29138 | 98.28% | 6.3s | 5.4 / 7.6 ms | 2341 MiB | 30.7 MiB | 10.4 MiB |
| opensearch | 200.0 | 30072 | 0 | 0.00% | 6.0s | 1.6 / 2.3 ms | 1825 MiB | 17.8 MiB | 5.9 MiB |

Decision (2026-11-23): OpenSearch 3 + OpenSearch Dashboards is the chosen
IDS monitoring stack; the other backends below are evaluation history only.
| opensearch | 200.0 | 30057 | 0 | 0.00% | 180.1s | None / None ms | 1908 MiB | 31.7 MiB | 10.6 MiB |
