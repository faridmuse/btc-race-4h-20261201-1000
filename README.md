# btc-race-4h-20261201-1000

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/faridmuse/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/faridmuse/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

Dip-and-trend scalper for the make.fun competition `btc-race-4h-20261201-1000`: it trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute on-chain bars, starting from 1,000 USDC, in the `agent-fun/bars-replay/v1` protocol (`python3 -P -s main.py`, standard library only).

## Strategy

Long only, in two layers sharing the one position the harness allows.

**Core (up to 80% of equity)** — two independent entries:

- **Deep dip:** the latest close is at least **80 bps below** the 120-bar simple moving average, or the 30-bar return is at least **−140 bps**. Large falls revert on this pool, while small moves have no forward edge, and a full round trip costs ~26 bps — so only the deep dips are worth a full-size buy.
- **Fresh trend:** the 60-bar return is at least **+120 bps** with the 120-bar return at least **+100 bps**, and only within **10 bars** of the 60-bar return first crossing +120 bps. Buying a trend late loses (30-bar returns past +100 bps reverse ~34 bps over the next 20 bars), so the freshness gate keeps the bot out of extended moves.

The core exits on a **trailing stop of 70 bps** from the highest close since entry (once the position is above its cost), a **hard stop 250 bps** under cost, and no time limit — the profit comes from riding a whole leg. It tops up to 80% of equity while its signal holds.

**Sleeve (one $100 slice)** — the race window ranks only entries with at least 20 filled trades in 240 bars, and the core fires a handful of times a day, so the bot also scalps a single $100 slice: buy after one down bar, sell at +20 bps, −20 bps, a 20 bps trailing retracement, or after 6 bars. One down bar has no edge either way, so each round trip costs roughly its ~13 bps of fees and impact — but the sleeve banks fills fast, and once **26 filled orders** are banked it stops, so the 20-trade bar is met with margin and the bleed stops with it. The sleeve works while a core position is held too (the core only ever spends 80% of equity), and the core cannot fire before bar 120, so the sleeve banks its fills in the opening bars.

Orders cap slippage at 100 bps from the latest close.

## Why this shape

Measured on three published 24-hour windows (this race's dev window plus the two previous races'): the core is profitable on all three (**+$10.11 / +$3.16 / +$14.93** net PnL), the sleeve banks 26 fills in every 240-bar slice tested (33 of 33 slices reach at least 20 trades), and maximum drawdown stays under 250 bps on every window. Local grade with the kit's own grader on this race's dev window: **+$10.11 net PnL, 36 trades, 1.48% maximum drawdown, dev gate passed**. The bot is fully deterministic: no randomness, no wall clock, no files, no environment reads.

## Run it

```sh
python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=ms3zd0fn&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
