| Backend | eps | events | indexed | drain (s) | RSS (MiB) | disk/10k (MiB) | p95 top-sig (ms) | p95 IOC (ms) | p95 corr (ms) | query errors |
|---|---|---|---|---|---|---|---|---|---|---|
| elasticsearch | 200 | 41273 | 98.9% | 8 | 2128 | 10.3 | 7 | 5 | 5 | 0 |
| graylog | 200 | 30078 | 100.0% | 8 | 2875 | 76.9 | 24 | 24 | 22 | 0 |
| loki | 200 | 28580 | 100.0% | 11 | 560 | 5.2 | 46 | 40 | 47 | 0 |
| openobserve | 200 | 26091 | 0.0% | 182 | 326 | 22.0 | 0 | 0 | 0 | 35 |
| opensearch | 200 | 40242 | 98.9% | 6 | 2416 | 13.1 | 7 | 5 | 6 | 0 |
| quickwit | 200 | 26050 | 97.5% | 6 | 169 | 96.5 | 2 | 3 | 5 | 0 |
| victorialogs | 200 | 24771 | 100.0% | 6 | 481 | 0.8 | 3 | 4 | 3 | 0 |

Notes
-----
- openobserve: no result — its HTTP API requires the OO-native `query.sql`
  search and a native ingest path; the ES-compatible route used by the harness
  is not accepted by 1.1.2, so it is excluded from the decision.
- Corpus: 2-3 minute synthetic runs at ~200 eps (see each JSON for the size).
- RSS = backend + shipper (+ Grafana where the profile runs it).
