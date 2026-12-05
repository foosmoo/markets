# ibp end-to-end runbook

Part of [the runbooks](README.md).

`ibp` slices Binance BTCUSDT 5-minute klines into the US, APAC, London and CME
fixing sessions. There is no manual step and no writes: the live test downloads
klines from Binance and slices them. The automated layers are enough.

| Layer | Command | Touches the network |
| --- | --- | --- |
| Offline suite | `make test` | no |
| Live suite (opt-in) | `make -C src/quant/ibp e2e` | yes, Binance |
| Manual run | `make -C src/quant/ibp run` | yes (unless klines are cached) |

## 1. Offline sanity first

```bash
make -C src/quant/ibp test
```

## 2. The live suite

```bash
make -C src/quant/ibp e2e
```

This downloads recent monthly klines and checks the slicer end to end.

## 3. The manual run (optional)

```bash
make -C src/quant/ibp run
```

Downloaded klines (monthly gzipped CSVs) and run snapshots land in the
repository-root `data/` (gitignored); override with `IBP_DATA_DIR`. A second run
reuses the cache.

## Notes

- Daily and weekly history beyond the cached window needs a download, so a first
  run is slower than the rest.
- Holidays are skipped and early closes shorten `US_RTH`; an overnight gap whose
  previous session is incomplete is left blank rather than guessed.
