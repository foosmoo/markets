# Forward Capital Allocation Playbook

This playbook models capital deployment for a `$20,000` Bitcoin accumulation budget over 52 weeks (December 2026 to December 2027). All simulations use version 507 of the Relative Risk Metric across six forward market scenarios. These scenarios represent mathematical modeling only, not financial advice.

- **Empirical tuning study:** [Empirical Tuning Study](./v507-tuning-study.md)
- **Implementation specification:** [Relative Risk Metric v507 Spec](../../specs/quant/risk/risk-metric-v507.md)

## Indicator Overview

The indicator scores where Bitcoin's weekly closing price sits inside a logarithmic price channel:

- **Relative Risk Metric:** Measures Bitcoin's weekly close inside a logarithmic channel around its 52-week simple moving average (`52W SMA`). A score of `0.0` sits at the channel floor. A score of `1.0` sits at the channel ceiling.
- **Scaling factor:** A time-decay multiplier anchored to `2016-04-04`. It narrows the upper and lower bounds over time as Bitcoin matures and cycle volatility falls.
- **Entry threshold:** A score at or below `0.24` triggers an entry signal. TradingView plots a green dot below that weekly candle.
- **Entry weight:** The modeled allocation percentage for each triggered week. It starts at `0%` on the `0.24` boundary and grows with **penetration depth** (how far the score drops below `0.24`). At a score of `0.0`, the weight reaches the **`Base`** setting (`20%` by default), subject to a **`Cutoff`** cap (`20%` by default).

## Modeling Rules

The simulations apply three mechanical rules to weekly signals:

1. **One event per weekly dot.** Each green dot corresponds to one weekly candle and so the strategy is one entry/exit action per dot. The next action arises when another weekly candle closes at or below the trigger (`0.24` in this modelling) and a new dot is printed.
2. **Confirmed weekly close timing.** Weekly candles close at `Sunday 00:00 UTC` (`Monday 11:00 AEDT`). Simulations evaluate confirmed weekly closes rather than intra-week readings, which can reverse before the close. Under this rule, an action on a forming bar represents that candle and does not repeat at Monday close.
3. **Consistent cash denominator.** Simulations apply each weekly percentage against one chosen reserve basis across three variations:
   - **Remaining Reserve (Base 20):** The default version 507 rule. Each entry multiplies the weekly weight by **unspent cash remaining** (`Base = 20%`, `Cutoff = 20%`). Cash never runs out early during a long bear market.
   - **Initial Pool (Base 20):** Multiplies each weekly weight by the **starting `$20,000` budget** (`Base = 20%`, `Cutoff = 20%`) until cash reaches zero. This spends faster in moderate declines but can empty the reserve before a late bottom.
   - **Remaining Reserve (Base 30):** Applies a higher `Base` (`30%`) and `Cutoff` (`30%`) to **unspent cash remaining**. This deploys more capital in moderate pullbacks while keeping cash available for deeper lows.

## Starting Market Context

The starting values below establish the `Week 0` baseline for `2026-12-07`:

- **Calibrated starting close:** `$46,498` gives a Risk Score of `0.216` and an opening entry weight of `3.55%`. On a `$20,000` budget, `Week 0` allocates `$710` and leaves `$19,290`.
- **52-week simple moving average:** Starts at `$72,790`. Late-2025 candles between `$85,000` and `$95,000` exit the 52-week window each week, pulling this average down by roughly `$800` per week.
- **Realized Price:** Roughly `$51,600`. Realized Price estimates the average on-chain cost basis of all circulating Bitcoin based on when each coin last moved. Spot price at `Week 0` trades `9.9%` below Realized Price.
- **Balanced Price:** Roughly `$36,300` (`70.6%` below the `$123,532` cycle peak). Balanced Price equals Realized Price minus Transferred Price and marks a common macro cycle floor.
- **Flat-price cutoff behavior:** If Bitcoin stays frozen at `$46,498` with no volatility, the falling 52-week moving average lifts the Risk Score back above `0.24` after 4 weeks. Total spend stops at `$1,832` (`9.2%` of the budget).

## Market Scenarios

All six 52-week forward paths graft onto confirmed weekly Bitcoin candles through `2026-11-30`:

1. **Scenario 1 (Fast V-Recovery):** A 2-week dip to `$44,200`, followed by a damped replay of the post-March 2020 rally above Realized Price.
2. **Scenario 2 (Sideways Chop Under Realized Price):** Price oscillates within `3.5%` of `$46,498` for 26 weeks (`$44,883` to `$48,114`) while the 52-week moving average catches down, then recovers to `$64,000`.
3. **Scenario 3 (Corridor Between Balanced and Realized Price):** Price drifts down and holds inside `$38,723` to `$42,277` for 20 weeks, remaining strictly between Balanced Price (`$36,300`) and Realized Price (`$51,600`), then recovers to `$66,000`.
4. **Scenario 4 (Grinding Multi-Leg Bear):** Replays the weekly percentage returns from `2022-06-13`. Price rallies above `$53,000` in summer, drops to test Balanced Price (`$36,775`) in `Week 22`, and finishes at `$59,588`.
5. **Scenario 5 (Capitulation Flush to Balanced Price):** Price drifts down for 5 weeks, flushes to `$34,800` in `Week 7` (briefly below Balanced Price), bases near `$37,000` to `$39,000` for 16 weeks, and recovers to `$62,000`.
6. **Scenario 6 (Deep Macro Washout):** Replays the steeper `2022-06-06` sequence. Price spends months below Balanced Price, bottoms at `$28,452` in `Week 23`, and finishes at `$45,397`.

## Allocation Summary

In the table below, **VWAP** means the volume-weighted average price across all simulated entry events in that scenario.

| Scenario | Entry Weeks | Lowest Price (Week) | Lowest Score | Remaining Reserve (Base 20) Spent | Cash Left Entering Low | BTC Bought / VWAP | Initial Pool (Base 20) Spent (Cash at Low) | Remaining Reserve (Base 30) Spent (Cash at Low) |
| --- | ---: | --- | ---: | --- | ---: | --- | --- | --- |
| **Scenario 1: Fast V-Recovery** | `4` | `$44,200` (`Week 1`) | `0.194` | `$2,591` (`13.0%`) | `96.4%` | `0.0571` / `$45,360` | `$2,717` (`13.6%`, `96.4%` left) | `$3,795` (`19.0%`, `94.7%` left) |
| **Scenario 2: Sideways Chop** | `4` | `$44,883` (`Week 8`) | `0.206` | `$2,669` (`13.3%`) | `86.7%` | `0.0586` / `$45,559` | `$2,809` (`14.0%`, `86.0%` left) | `$3,902` (`19.5%`, `80.5%` left) |
| **Scenario 3: Corridor (`$38.7k` to `$42.3k`)** | `18` | `$38,723` (`Week 6`) | `0.155` | `$12,269` (`61.3%`) | `66.6%` | `0.2993` / `$40,996` | `$18,406` (`92.0%`, `60.8%` left) | `$15,309` (`76.5%`, `53.7%` left) |
| **Scenario 4: Grinding Bear (2022 Replay)** | `11` | `$36,775` (`Week 22`) | `0.188` | `$5,549` (`27.7%`) | `82.6%` | `0.1389` / `$39,961` | `$6,345` (`31.7%`, `81.3%` left) | `$7,792` (`39.0%`, `74.7%` left) |
| **Scenario 5: Capitulation Flush (`$34.8k`)** | `23` | `$34,800` (`Week 7`) | `0.101` | `$15,019` (`75.1%`) | `71.8%` | `0.3845` / `$39,065` | `$20,000` (`100.0%`, `67.7%` left) | `$17,619` (`88.1%`, `60.4%` left) |
| **Scenario 6: Deep Washout (`$28.5k`)** | `31` | `$28,452` (`Week 23`) | `0.060` | `$19,102` (`95.5%`) | `10.6%` | `0.5385` / `$35,472` | `$20,000` (`100.0%`, `0.0%` left) | `$19,836` (`99.2%`, `3.1%` left) |

## Purchase Price and Year-End Value

The table below compares **Remaining Reserve (Base 20)** against two passive benchmarks:

- **Equal-Dollar Entry DCA:** Splits the exact same total dollar amount evenly across all triggered entry weeks. Positive edge means dynamic weights achieved a lower VWAP than flat sizing across the same entry window.
- **Constant Weekly DCA:** Allocates `$377.36` every week across all 53 weeks (`$20,000` total), ignoring the indicator.
- **Year-End Portfolio Value:** Total Bitcoin accumulated times the `Week 52` closing price, plus unspent cash.

| Scenario | Week 52 Close | Base 20 VWAP | Equal-Dollar Entry VWAP | Dynamic Sizing Edge | Constant Weekly VWAP | Base 20 Year-End Value | Base 30 Year-End Value | Constant Weekly Value |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: |
| **Scenario 1** | `$151,684` | `$45,360` | `$45,713` | `+0.77%` | `$69,727` | `$26,073` | `$28,895` | `$43,508` |
| **Scenario 2** | `$64,000` | `$45,559` | `$45,677` | `+0.26%` | `$50,155` | `$21,080` | `$21,579` | `$25,521` |
| **Scenario 3** | `$66,000` | `$40,996` | `$40,853` | `-0.35%` | `$46,400` | `$27,483` | `$29,210` | `$28,448` |
| **Scenario 4** | `$59,588` | `$39,961` | `$40,503` | `+1.34%` | `$48,819` | `$22,725` | `$23,784` | `$24,412` |
| **Scenario 5** | `$62,000` | `$39,065` | `$39,273` | `+0.53%` | `$43,893` | `$28,818` | `$30,060` | `$28,251` |
| **Scenario 6** | `$45,397` | `$35,472` | `$34,065` | `-4.13%` | `$37,776` | `$25,345` | `$25,108` | `$24,035` |

![Forward Capital Allocation Scenarios](./assets/v507-forward-allocation.png)

## Sample Weekly Ledgers

The ledgers below show triggered entry weeks under the default **Remaining Reserve (Base 20)** rule for Scenarios 2, 3, and 5.

### Scenario 2: Sideways Chop Under Realized Price

| Week | Date | Closing Price | 52W SMA | Risk Score | Entry Weight | Cash Spent | Cash Left | BTC Bought |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Week 0` | `2026-12-07` | `$46,498` | `$72,790` | `0.2161` | `3.55%` | `$710` | `$19,290` | `0.01527` |
| `Week 1` | `2026-12-14` | `$45,159` | `$71,954` | `0.2060` | `4.62%` | `$890` | `$18,400` | `0.01971` |
| `Week 2` | `2026-12-21` | `$44,976` | `$71,129` | `0.2102` | `4.19%` | `$770` | `$17,630` | `0.01713` |
| `Week 3` | `2026-12-28` | `$46,109` | `$70,256` | `0.2311` | `1.69%` | `$298` | `$17,331` | `0.00647` |

After `Week 3`, the falling 52-week moving average catches down to spot price. When price dips to `$44,883` in `Week 8`, the moving average is `$66,704` (`Risk Score = 0.2449`), so no further entries trigger.

### Scenario 3: Corridor Between Balanced and Realized Price

| Week | Date | Closing Price | 52W SMA | Risk Score | Entry Weight | Cash Spent | Cash Left | BTC Bought |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Week 0` | `2026-12-07` | `$46,498` | `$72,790` | `0.2161` | `3.55%` | `$710` | `$19,290` | `0.01527` |
| `Week 1` | `2026-12-14` | `$44,920` | `$71,949` | `0.2031` | `4.91%` | `$948` | `$18,342` | `0.02110` |
| `Week 2` | `2026-12-21` | `$43,396` | `$71,094` | `0.1903` | `6.14%` | `$1,126` | `$17,216` | `0.02596` |
| `Week 3` | `2026-12-28` | `$41,923` | `$70,140` | `0.1783` | `7.22%` | `$1,243` | `$15,973` | `0.02964` |
| `Week 4` | `2027-01-04` | `$40,500` | `$69,171` | `0.1666` | `8.23%` | `$1,314` | `$14,659` | `0.03244` |
| `Week 5` | `2027-01-11` | `$39,075` | `$68,122` | `0.1549` | `9.19%` | `$1,347` | `$13,312` | `0.03448` |
| `Week 6` (low) | `2027-01-18` | `$38,723` | `$67,202` | `0.1573` | `8.99%` | `$1,197` | `$12,115` | `0.03091` |
| `Weeks 7 to 15` | `Jan to Mar 2027` | `$38.7k to $42.3k` | `$66.5k to $62.3k` | `0.178 to 0.236` | `0.86% to 7.29%` | `$4,067` | `$8,049` | `0.10105` |
| `Weeks 19 to 20` | `Apr 2027` | `$38.7k to $39.1k` | `$59.8k to $59.0k` | `0.228 to 0.230` | `1.85% to 2.14%` | `$318` | `$7,731` | `0.00817` |

### Scenario 5: Capitulation Flush to Balanced Price

| Window | Dates | Price Path | Score Range | Active Weeks | Cash Spent | Cash Left | Summary |
| --- | --- | --- | --- | ---: | ---: | ---: | --- |
| `Weeks 0 to 5` | `Dec 2026 to Jan 2027` | `$46.5k to $43.4k` | `0.210 to 0.216` | `6` | `$4,355` | `$15,645` | Gradual pre-flush scaling near `4%` per week. |
| `Weeks 6 to 8` | `Jan 18 to Feb 1, 2027` | `$39.5k -> $34.8k -> $36.2k` | `0.101 to 0.166` | `3` | `$4,586` | `$11,059` | Trough week (`$34,800`) allocates `13.25%` (`$1,902`). |
| `Weeks 9 to 22` | `Feb 8 to May 10, 2027` | `$37.0k to $39.0k` | `0.147 to 0.231` | `14` | `$6,078` | `$4,981` | Completes bottom base with `24.9%` cash reserve intact. |

## Modeling Findings

1. **Remaining Reserve preserves capital in extended drawdowns.** In Scenario 6, the fixed `$20,000` Initial Pool rule reaches `$0` cash before `Week 23` (`$28,452`) at a `$37,051` VWAP. Remaining Reserve (`Base 20`) retains `10.6%` cash entering `Week 23` at a `$35,472` VWAP.
2. **A falling moving average compresses the entry window near `$46,000`.** Unless price moves down toward `$42,000` or lower, the declining 52-week SMA lifts the Risk Score back above `0.24` after roughly 4 weeks (`9%` to `13%` deployed).
3. **A higher `Base` dial trades reserve depth for faster corridor deployment.** Increasing `Base` from `20` to `30` raises deployment in the `$38.7k` to `$42.3k` corridor from `61.3%` to `76.5%`, while leaving `3.1%` cash entering `Week 23` in Scenario 6.
