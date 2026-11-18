# markets

Two standalone Python 3.14 scripts. Each project has its own virtualenv; create it with `make install` inside that directory.

## rebalance-arb

Scans Nasdaq-100 names around index rebalance dates and flags earnings collisions.

```bash
cd rebalance-arb
make install
make test
make run
```

## ibit_intraday_btc_proxy

Slices Binance BTCUSDT 5-minute klines into US, APAC, London, and CME fixing sessions. Downloaded klines and run snapshots land in `data/`, which is gitignored.

```bash
cd ibit_intraday_btc_proxy
make install
make run
```
