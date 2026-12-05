# rebalance-arb end-to-end runbook

Part of [the runbooks](README.md).

`rebalance-arb` projects Nasdaq-100 weights at the next rebalance and flags
names with large expected index flows. There is no manual step and no writes:
the live test pulls prices and company data. The automated layers are enough.

| Layer | Command | Touches the network |
| --- | --- | --- |
| Offline suite | `make test` | no |
| Live suite (opt-in) | `make -C src/quant/rebalance_arb e2e` | yes, Yahoo / Wikipedia |
| Manual run | `make -C src/quant/rebalance_arb run` | yes |

## 1. Offline sanity first

```bash
make -C src/quant/rebalance_arb test
```

## 2. The live suite

```bash
make -C src/quant/rebalance_arb e2e
```

## 3. The manual run (optional)

```bash
make -C src/quant/rebalance_arb run
```

Useful flags: `--as-of YYYY-MM-DD`, `--min-change`, `--max-candidates`,
`--mock-catalysts` (placeholder catalysts, labelled `[MOCK]`).

## Notes

- Shares come from Yahoo, not Nasdaq's published Index Shares, so every weight
  is an estimate.
- Any failed fetch marks the report **DEGRADED** and lists the failures; no
  substitute data is used. A DEGRADED report is a valid result, not a crash.
