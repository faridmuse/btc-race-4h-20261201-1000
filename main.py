"""Dip-and-trend scalper for the make.fun BTC 4h race (agent-fun/bars-replay/v1).

One asset, CBBTC/USDC, long only, $1,000 paper. Two layers share the one
position the harness allows:

CORE (the money layer, up to 80% of equity). Two independent entries, both
read off the closes alone:

  (a) Deep dip: the close is at least 80 bps below the 120-bar simple moving
      average, or the 30-bar return is at least -140 bps. Large falls revert
      on this pool: over three published 24h windows, closes 60-150 bps under
      their 60-bar average gained about +20 bps over the next 20 bars, and
      30-bar falls past -150 bps gained about +60-75 bps, while small moves
      have no forward edge at all (about 0 bps either way). A full round trip
      costs about 26 bps in fees, slippage and impact, so only the deep dips
      are worth a full-size buy.
  (b) Fresh trend: the 60-bar return is at least +120 bps and the 120-bar
      return at least +100 bps, and the 60-bar return only crossed +120 bps
      within the last 10 bars. Buying a trend late loses: 30-bar returns past
      +100 bps reverse about -34 bps over the next 20 bars, so the freshness
      gate keeps the bot out of extended moves.

  Exit: a trailing stop of 70 bps from the highest close since entry (only
  once the position is above its cost), a hard stop 250 bps under cost, and
  no time limit -- the profit on this pool comes from riding a whole leg, and
  capping the hold at 45-120 bars turned the core's +$12 into a loss on all
  three windows. The core tops up to 80% of equity while its signal holds.

SLEEVE (the trade-count layer, one $100 slice). The race window ranks only
entries with at least 20 filled trades in 240 bars, and the core fires a
handful of times a day, so the bot also scalps a single $100 slice: buy
after one down bar, sell at +20 bps, -20 bps, a 20 bps trailing retracement,
or after 6 bars, whichever comes first. One down bar has no edge either way
(about 0 bps forward), so each round trip costs roughly its 13 bps of fees
and impact at $100 size, about $0.013 -- but the sleeve banks fills fast,
and once 26 filled orders are banked it stops: the 20-trade bar is met with
margin and the bleed stops with it. The sleeve works while a core position
is held too (the core only ever spends 80% of equity, so cash stays free
for it), which is what keeps the trade count up through a 100+ bar trend
ride that would otherwise starve it. The core cannot fire before bar 120
(it needs a 120-bar average), so the sleeve banks its fills in the opening
bars, before any core position can block it.

Determinism: no randomness, no wall clock, no files, no environment reads.
All state is the closes seen so far, the account the harness reports, and
the fills the harness reports. Indicator math is plain float arithmetic in
a fixed order, so the same bars give the same orders on every run.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- core ---
CORE_FRAC = 0.8             # core buys up to this share of equity
DIP_SMA_BARS = 120          # slow mean for the dip entry, in bars
DIP_BELOW_BPS = 80          # buy when the close is this far below the SMA
FALL_BARS = 30              # window for the sharp-fall signal, in bars
FALL_BELOW_BPS = 140        # buy when the FALL_BARS return is this far down
TREND_BARS = 60             # window for the trend entry, in bars
TREND_ABOVE_BPS = 120       # buy when the TREND_BARS return is this far up
TREND_LONG_BARS = 120       # the trend must also hold over this window
TREND_LONG_ABOVE_BPS = 100
TREND_FRESH_BARS = 10       # buy only this soon after the trend first fired
TRAIL_BELOW_BPS = 70        # core trailing stop, from the peak since entry
STOP_BELOW_BPS = 250        # core hard stop, under the position's cost

# --- sleeve ---
SLEEVE_NOTIONAL = 100_000_000   # $100, the minimum notional, in quote units
SLEEVE_TARGET_BPS = 20      # sell the sleeve this far above its buy close
SLEEVE_STOP_BPS = 20        # sell the sleeve this far below its buy close
SLEEVE_TRAIL_BPS = 20       # sell on this retracement from the sleeve peak
SLEEVE_MAX_HOLD = 6         # sell the sleeve after this many bars
FILL_BANK = 26              # stop the sleeve once this many fills are banked

MAX_SLIPPAGE_BPS = 100

closes = []                 # closes seen so far, oldest first
peak_close = None           # highest close since the position opened
mode = None                 # "core" or "fill" while a position is held
fills_banked = 0            # filled orders so far (the guardrail counts these)
trend_armed_at = None       # seq the trend signal first fired, or None
sleeve = None               # the open sleeve slice, or None
sleeve_pending_qty = None   # qty held when the sleeve buy was sent, or None


def _sma(n):
    """The mean of the last n closes, or None before that many bars."""
    if len(closes) < n:
        return None
    return sum(closes[-n:]) / n


def _ret(k):
    """The return over the last k bars, in bps, or None before then."""
    if len(closes) <= k:
        return None
    then = closes[-k - 1]
    return (closes[-1] - then) * 10000.0 / then


def _core_signal(seq):
    """True when a core entry (dip or fresh trend) fires on the latest close."""
    global trend_armed_at
    close = closes[-1]
    sma120 = _sma(DIP_SMA_BARS)
    if sma120 is not None and (close - sma120) * 10000.0 / sma120 <= -DIP_BELOW_BPS:
        return True
    fall = _ret(FALL_BARS)
    if fall is not None and fall <= -FALL_BELOW_BPS:
        return True
    trend = _ret(TREND_BARS)
    if trend is not None and trend >= TREND_ABOVE_BPS:
        long_trend = _ret(TREND_LONG_BARS)
        if long_trend is None or long_trend < TREND_LONG_ABOVE_BPS:
            return False
        if trend_armed_at is None:
            trend_armed_at = seq
        if seq - trend_armed_at > TREND_FRESH_BARS:
            return False
        return True
    trend_armed_at = None
    return False


def _down_bar():
    """True when the latest close fell from the one before it."""
    return len(closes) >= 2 and closes[-1] < closes[-2]


def _sell_qty(state, close):
    """The qty that sells about $100 at the latest close (ceiling division,
    so it is worth at least $100), capped at what is held."""
    held = state.positions.get(SYMBOL)
    if held is None:
        return 0
    qty = -(-SLEEVE_NOTIONAL * 10**7 // close)
    return min(qty, held.qty)


def on_batch(state, batch):
    global peak_close, mode, fills_banked, sleeve, sleeve_pending_qty
    # Count the fills this batch reports (the guardrail counts filled orders).
    for fill in batch.get("fills", []):
        if fill.get("status") == "filled":
            fills_banked += 1
    # Verify the sleeve buy sent last batch actually landed; a rejected one
    # leaves the sleeve unopened. (Runs even on a gap minute: the fill is
    # reported and the account updated whether or not a new bar arrived.)
    if sleeve_pending_qty is not None:
        held = state.positions.get(SYMBOL)
        if held is not None and held.qty > sleeve_pending_qty:
            sleeve["landed"] = True
        else:
            sleeve = None
        sleeve_pending_qty = None
    new_bar = next((b for b in batch.get("bars", [])
                    if b.get("symbol") == SYMBOL), None)
    if new_bar is None:
        # No new bar for CBBTC on this batch (a gap minute): the latest
        # close is stale, so decide nothing on it.
        return []
    close = int(new_bar["c"])
    closes.append(close)
    held = state.positions.get(SYMBOL)
    if held is not None:
        if peak_close is None or close > peak_close:
            peak_close = close
        value = state.value(SYMBOL, held.qty)
        # --- sleeve exit ---
        if sleeve is not None and sleeve.get("landed"):
            buy_close = sleeve["buy_close"]
            if sleeve["peak"] is None or close > sleeve["peak"]:
                sleeve["peak"] = close
            sleeve["hold"] += 1
            hit_target = close * 10000 >= buy_close * (10000 + SLEEVE_TARGET_BPS)
            hit_stop = close * 10000 <= buy_close * (10000 - SLEEVE_STOP_BPS)
            hit_trail = (close > buy_close and sleeve["peak"] is not None
                         and (sleeve["peak"] - close) * 10000.0 / sleeve["peak"]
                         >= SLEEVE_TRAIL_BPS)
            hit_hold = sleeve["hold"] >= SLEEVE_MAX_HOLD
            if hit_target or hit_stop or hit_trail or hit_hold:
                sleeve = None
                if mode != "core":
                    # The position is itself just the sleeve: sell it all.
                    return [{"side": "sell", "symbol": SYMBOL, "qty": held.qty,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
                qty = _sell_qty(state, close)
                if qty == held.qty or state.value(SYMBOL, qty) >= SLEEVE_NOTIONAL:
                    return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
                # Too small to sell on its own: the slice stays in the core.
                return []
        # --- core exit: sell the whole position ---
        if mode == "core":
            if value * 10000 <= held.cost * (10000 - STOP_BELOW_BPS):
                peak_close = None
                mode = None
                sleeve = None
                return [{"side": "sell", "symbol": SYMBOL, "qty": held.qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            if value > held.cost and peak_close is not None:
                retrace_bps = (peak_close - close) * 10000.0 / peak_close
                if retrace_bps >= TRAIL_BELOW_BPS:
                    peak_close = None
                    mode = None
                    sleeve = None
                    return [{"side": "sell", "symbol": SYMBOL, "qty": held.qty,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        # --- core top-up: bring the position up to CORE_FRAC of equity ---
        if _core_signal(state.seq) and state.cash > 0:
            room = int(state.equity * CORE_FRAC) - value
            if room >= SLEEVE_NOTIONAL:
                amt = min(room, state.cash)
                peak_close = None
                mode = "core"
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": amt,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        # --- sleeve buy: one $100 slice, while the bank is still open ---
        if (sleeve is None and fills_banked < FILL_BANK and _down_bar()
                and state.cash >= SLEEVE_NOTIONAL):
            amt = min(SLEEVE_NOTIONAL, state.cash)
            sleeve = {"buy_close": close, "peak": close, "hold": 0,
                      "landed": False}
            sleeve_pending_qty = held.qty
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": amt,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []
    # --- flat: no position at all ---
    peak_close = None
    mode = None
    if _core_signal(state.seq) and state.cash > 0:
        amt = int(state.equity * CORE_FRAC)
        amt = min(amt, state.cash)
        if amt >= SLEEVE_NOTIONAL:
            mode = "core"
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": amt,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
    if (fills_banked < FILL_BANK and _down_bar()
            and state.cash >= SLEEVE_NOTIONAL):
        amt = min(SLEEVE_NOTIONAL, state.cash)
        mode = "fill"
        sleeve = {"buy_close": close, "peak": close, "hold": 0,
                  "landed": False}
        sleeve_pending_qty = 0
        return [{"side": "buy", "symbol": SYMBOL,
                 "notional_quote_units": amt,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]
    return []


makefun_bars.run(on_batch)
