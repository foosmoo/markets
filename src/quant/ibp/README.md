# ibp

![ideation](../../../docs/assets/badges/ideation.svg)

Barebones proof of concept: single-module session slicer with basic offline checks; CLI surface and operational tooling are still tentative.

Slices Binance BTCUSDT 5-minute klines into US, APAC, London, and CME fixing sessions.

Package: `src/quant/ibp/`. Tests: `tests/quant/ibp/`. Downloaded klines (monthly gzipped CSVs) and run snapshots land in the repository-root `data/` directory, which is gitignored. Override the path with `IBP_DATA_DIR`.

```bash
# from the repository root
make install
make -C src/quant/ibp test
make -C src/quant/ibp run
```

Only NYSE sessions appear in the daily table. Holidays are skipped, 13:00 early closes shorten `US_RTH`, and each overnight gap runs from the previous NYSE session's close. If that session's klines are incomplete, the gap is left blank.

## Related docs

- Runbook: [`docs/runbooks/ibp-e2e.md`](../../../docs/runbooks/ibp-e2e.md)
