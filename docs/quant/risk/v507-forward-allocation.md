# Relative Risk Metric v507 — Forward Capital Allocation Playbook (`$20,000` Budget)

52-week forward capital deployment analysis (`Dec 2026 → Dec 2027`) under **Relative Risk Metric v507** (`SMA = 52W`, `Upper = 4.5^sf`, `Lower = 0.35^sqrt(sf)`, `Anchor = 2016-04-04`, Entry `<= 0.24`, `W2` excess weighting), modeling six market paths anchored to BTC on-chain valuation levels.

- **Empirical tuning study:** [`docs/quant/risk/v507-tuning-study.md`](./v507-tuning-study.md)
- **Implementation spec:** [`docs/specs/risk-metric-v507.md`](../../specs/risk-metric-v507.md)

## 1. Execution Mechanics

- **One weekly green dot = at most one buy per week:** Each plotted entry weight represents the confirmed weekly candle. Once a weekly dot is actioned, no further action occurs until the next weekly bar printing `Risk <= 0.24`.
- **Confirmed close vs. intra-week front-run:** Weekly candles close at `Sunday 00:00 UTC` (`Monday 11:00 AEDT`). Actioning on the confirmed weekly close prevents intra-week dot reversals; if executing intra-week, treat that week's candle as already spent.
- **Remaining Reserve vs. Initial Pool denominator:** Applying each bar's `%` to **remaining unallocated cash** (`rem * w_k`) is the default v507 rule—it deploys aggressively in deep capitulation while making cash exhaustion mathematically impossible during multi-quarter bear winters. Applying `%` to the **fixed initial `$20,000` pool** (`20000 * w_k`) accelerates deployment in shallow corridors (`S3`) at the risk of hitting `$0` cash early in extended drawdowns (`S5`–`S6`).

---

## 2. Starting Calibration & Market Context (`Dec 2026`)

- **Anchor Week (`W+0`, `2026-12-07`):** Calibrated weekly close **`$46,498`**, giving **`Risk = 0.216`** and an opening **Entry Weight = `3.55%`** (`$710` on `$20,000`, leaving `$19,290`).
- **Rolling `52W SMA` at `W+0`:** **`$72,790`**, dropping `~$800/wk` early on as late-2025 `$85k–$95k` candles exit the 52-week window.
- **On-Chain Guardrails:** Realized Price **`~$51,600`** (`W+0` sits `~9.9%` under Realized); Balanced Price **`~$36,300`** (`-70.6%` off the `$123.5k` cycle high).
- **Zero-Vol Pure Flat Reference:** If spot sits frozen at `$46,498` with zero weekly chop, the falling `52W SMA` pulls `Risk` back above `0.24` after **4 weeks**, deploying **`$1,832` (`9.2%`)**.

---

## 3. Six-Scenario Allocation Summary (`$20,000` Reserve, 52-Week Horizon)

All forward trajectories are grafted onto confirmed weekly `INDEX:BTCUSD` history through `2026-11-30`:

| Scenario | Active Wks | Min Price (`Wk`) | Min Risk | Default `Rem B20` Deployed | Cash Entering Trough | `Rem B20` BTC / VWAP | `Pool B20` (`$20k` Denom) | `Rem B30` (`Base=30, Cap=30%`) |
| --- | ---: | --- | ---: | --- | ---: | --- | --- | --- |
| **S1: Fast V-Recovery (`2020` Analogue)** | `4` | `$44,200` (`W+1`) | `0.194` | `$2,591` (`13.0%`) | `96.4%` | `0.0571` / `$45,360` | `$2,717` (`13.6%`, `96.4%` left) | `$3,795` (`19.0%`, `94.7%` left) |
| **S2: Flat Chop Under Realized (`26w` Base)** | `4` | `$44,883` (`W+8`) | `0.206` | `$2,669` (`13.3%`) | `86.7%` | `0.0586` / `$45,559` | `$2,809` (`14.0%`, `86.0%` left) | `$3,902` (`19.5%`, `80.5%` left) |
| **S3: `[Balanced, Realized]` Corridor (`20w`)** | `18` | `$38,723` (`W+6`) | `0.155` | `$12,269` (`61.3%`) | `66.6%` | `0.2993` / `$40,996` | `$18,406` (`92.0%`, `60.8%` left) | `$15,309` (`76.5%`, `53.7%` left) |
| **S4: Grinding Bear (`2022 Jun-13` Analogue)** | `11` | `$36,775` (`W+22`) | `0.188` | `$5,549` (`27.7%`) | `82.6%` | `0.1389` / `$39,961` | `$6,345` (`31.7%`, `81.3%` left) | `$7,792` (`39.0%`, `74.7%` left) |
| **S5: Capitulation Flush (`$34.8k` + `16w` Base)** | `23` | `$34,800` (`W+7`) | `0.101` | `$15,019` (`75.1%`) | `71.8%` | `0.3845` / `$39,065` | `$20,000` (`100.0%`, `67.7%` left) | `$17,619` (`88.1%`, `60.4%` left) |
| **S6: Deep Macro Washout (Sub-Balanced `~$28.5k`)** | `31` | `$28,452` (`W+23`) | `0.060` | `$19,102` (`95.5%`) | `10.6%` | `0.5385` / `$35,472` | `$20,000` (`100.0%`, `0.0%` left) | `$19,836` (`99.2%`, `3.1%` left) |

### VWAP Execution Quality & `W+52` Mark-to-Market

| Scenario | `W+52` Close | `Rem B20` VWAP | Active Eq-DCA VWAP | `W2` VWAP Edge | Blind `53w` DCA VWAP | `Rem B20` MTM | `Rem B30` MTM | Blind DCA MTM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **S1** | `$151,684` | `$45,360` | `$45,713` | `+0.77%` | `$69,727` | `$26,073` | `$28,895` | `$43,508` |
| **S2** | `$64,000` | `$45,559` | `$45,677` | `+0.26%` | `$50,155` | `$21,080` | `$21,579` | `$25,521` |
| **S3** | `$66,000` | `$40,996` | `$40,853` | `-0.35%` | `$46,400` | `$27,483` | `$29,210` | `$28,448` |
| **S4** | `$59,588` | `$39,961` | `$40,503` | `+1.34%` | `$48,819` | `$22,725` | `$23,784` | `$24,412` |
| **S5** | `$62,000` | `$39,065` | `$39,273` | `+0.53%` | `$43,893` | `$28,818` | `$30,060` | `$28,251` |
| **S6** | `$45,397` | `$35,472` | `$34,065` | `-4.13%` | `$37,776` | `$25,345` | `$25,108` | `$24,035` |

![Forward Capital Allocation Suite](./assets/v507-forward-allocation.png)

---

## 4. Key Regime Ledgers (`Rem B20`)

Full active-week schedules for all 6 scenarios are reproducible from the forward suite; the three benchmark regimes below illustrate flat-base cutoffs (`S2`), sustained `[Balanced, Realized]` accumulation (`S3`), and Balanced-Price capitulation (`S5`).

### `S2` — Flat Chop Under Realized (`$44.7k–$47.9k` Base, 26w)

| Week | Date | Close | 52W SMA | Risk `m` | Weight | Spend (`$`) | Rem Cash (`$`) | BTC Bought |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `W+00` | `2026-12-07` | `$46,498` | `$72,790` | `0.2161` | `3.55%` | `$710` | `$19,290` | `0.01527` |
| `W+01` | `2026-12-14` | `$45,159` | `$71,954` | `0.2060` | `4.62%` | `$890` | `$18,400` | `0.01971` |
| `W+02` | `2026-12-21` | `$44,976` | `$71,129` | `0.2102` | `4.19%` | `$770` | `$17,630` | `0.01713` |
| `W+03` | `2026-12-28` | `$46,109` | `$70,256` | `0.2311` | `1.69%` | `$298` | `$17,331` | `0.00647` |

*After `W+3`, the falling `52W SMA` catches down quickly enough that the `W+8` dip to `$44,883` (`SMA = $66,704`) reads `Risk = 0.2449`, halting new entries.*

### `S3` — `[Balanced, Realized]` Corridor (`$38.7k–$42.3k`, 20w)

| Week | Date | Close | 52W SMA | Risk `m` | Weight | Spend (`$`) | Rem Cash (`$`) | BTC Bought |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `W+00` | `2026-12-07` | `$46,498` | `$72,790` | `0.2161` | `3.55%` | `$710` | `$19,290` | `0.01527` |
| `W+01` | `2026-12-14` | `$44,920` | `$71,949` | `0.2031` | `4.91%` | `$948` | `$18,342` | `0.02110` |
| `W+02` | `2026-12-21` | `$43,396` | `$71,094` | `0.1903` | `6.14%` | `$1,126` | `$17,216` | `0.02596` |
| `W+03` | `2026-12-28` | `$41,923` | `$70,140` | `0.1783` | `7.22%` | `$1,243` | `$15,973` | `0.02964` |
| `W+04` | `2027-01-04` | `$40,500` | `$69,171` | `0.1666` | `8.23%` | `$1,314` | `$14,659` | `0.03244` |
| `W+05` | `2027-01-11` | `$39,075` | `$68,122` | `0.1549` | `9.19%` | `$1,347` | `$13,312` | `0.03448` |
| `W+06` ** | `2027-01-18` | `$38,723` | `$67,202` | `0.1573` | `8.99%` | `$1,197` | `$12,115` | `0.03091` |
| `W+07..15` | `Jan–Mar 27` | `$38.7k–$42.3k` | `$66.5k→$62.3k` | `0.178..0.236` | `0.86%–7.29%` | `$4,067` | `$8,049` | `0.10105` |
| `W+19..20` | `Apr 2027` | `$38.7k–$39.1k` | `$59.8k→$59.0k` | `0.228..0.230` | `1.85%–2.14%` | `$318` | `$7,731` | `0.00817` |

### `S5` — Capitulation Flush to Balanced (`$34.8k` + `16w` Base)

| Window | Dates | Price Path | Risk Range | Weeks | Spend (`$`) | Rem Cash (`$`) | Notes |
| --- | --- | --- | --- | ---: | ---: | ---: | --- |
| `W+00..05` | `Dec 26 – Jan 27` | `$46.5k → $43.4k` | `0.210..0.216` | `6` | `$4,355` | `$15,645` | Gradual pre-flush scaling (`~4%/wk`). |
| `W+06..08` | `Jan 18 – Feb 01` | `$39.5k → $34.8k → $36.2k` | **`0.101..0.166`** | `3` | **`$4,586`** | `$11,059` | Trough week `W+07` (`$34.8k`) fires `13.25%` (`$1,902`). |
| `W+09..22` | `Feb 08 – May 10` | `$37.0k–$39.0k` | `0.147..0.231` | `14` | `$6,078` | `$4,981` | Base completes cleanly with `$4,981` (`24.9%`) reserve intact. |

---

## 5. Sizing Takeaways

1. **Remaining-Reserve (`Rem B20`) prevents premature cash exhaustion:** In deep multi-leg bears (`S5`–`S6`), fixed `$20k`-pool sizing (`Pool B20`) runs completely out of cash before `S6`'s `W+23` trough (`0.0%` left at `$28,452`, VWAP `$37,051`), whereas `Rem B20` keeps `10.6%` (`S6`) to `71.8%` (`S5`) dry powder intact for the trough and achieves a `$35,472` VWAP in `S6`.
2. **Expect slower utilization when price sits just below Realized Price (`S1`–`S2`):** When spot holds near `$45k–$46k`, the falling `52W SMA` quickly lifts `Risk` back above `0.24`, capping deployment at `~9%–13%` (`$1,832–$2,669`).
3. **Optional `Base = 25–30` conviction tilt:** Default `Rem B20` deploys `61.3%` in a 20-week `[Balanced, Realized]` corridor (`S3`) and `75.1%` in `S5`. Increasing `Base` to `30` (`Cutoff = 0.30`) raises corridor deployment to **`76.5%`** (`S3`) / **`88.1%`** (`S5`) while still leaving `3.1%` reserve entering the `S6` trough.
