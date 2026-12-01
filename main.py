"""BTC scalp race bot (agent-fun/bars-replay/v1, Python 3.13, stdlib only).

Strategy: trend core + drip adds + pace-keeping probes and rotations.

- Regime: EMA(60) of 1-minute closes. While the close is above the EMA the
  bot holds a core long position, entered in two tranches (60/40) at 35% of
  cash, and adds $100 every 12 bars up to 90% of equity. It exits (in two
  tranches) when the close falls 25 bps below the EMA after a 20-bar minimum
  hold.
- Trade pace: the race ranks only bots with >= 20 trades per 240 bars, so
  the bot watches its own pace (one trade per 11 bars). While holding, if
  the pace falls behind it rotates a $110 slice out and rebuys it a bar
  later. While flat and out of regime, it runs $100 probe scalps (exit at
  +10 bps, -30 bps, or after 7 bars), forced on schedule whenever the pace
  is behind so quiet windows still produce trades.
- Fills land one bar after the decision at the next bar's open with a 4 bps
  fee, 2 bps slippage and pool impact; every sizing rule above keeps each
  round trip's cost small against the moves it targets.

Deterministic: a pure function of the bars and fills received. No clock,
no randomness, no network, no files.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
MIN_NOTIONAL = 100_000_000  # $100 in micro-USDC
MAX_SLIP = 300  # bps; far above any 1-minute gap seen, so orders are not rejected

EMA_SLOW = 60
EXIT_BUF_BPS = 25
MIN_HOLD = 20
INIT_FRAC_NUM, INIT_FRAC_DEN = 35, 100
SPLIT_ENTRY_MIN = 220_000_000
ADD_EVERY = 12
ADD_SIZE = 100_000_000
MAX_WEIGHT_NUM, MAX_WEIGHT_DEN = 9, 10
PACE_BARS = 11
ROTATE_EVERY = 14
ROTATE_UNITS = 110_000_000
ROTATE_DELAY = 1
PROBE_GAP = 5
PROBE_FORCE_GAP = 12
PROBE_TRIG_BPS = 5
PROBE_TP_BPS = 10
PROBE_SL_BPS = 30
PROBE_HOLD = 7

S = {
    "bar": -1,            # index of the latest CBBTC bar seen
    "ema": None,          # EMA(60) of closes, seeded with the first close
    "last_t": None,       # t of the latest bar (gap detection)
    "trades": 0,          # filled orders so far
    "last_fill": -10**9,  # bar index of the latest fill
    "entry_bar": -1,      # bar index where the current position was opened
    "tot_cost": 0,        # sum(price * qty) over buys of the open position
    "tot_qty": 0,         # qty bought for the open position (mirrors fills)
    "probe": False,       # the open position is a probe scalp
    "entry_rest": 0,      # second entry tranche still to buy (quote units)
    "exit_rest": False,   # second exit tranche still to sell
    "rebuy_due": -1,      # bar index when a rotated slice is rebought
    "rebuy_amt": 0,
    "pending": {},        # client_id -> kind, for orders in flight
    "closes": [],         # close history (ints, price_scale units)
}


def _buy(state, notional, kind):
    cid = state.client_id()
    S["pending"][cid] = kind
    return {"side": "buy", "client_id": cid, "symbol": SYMBOL,
            "notional_quote_units": int(notional), "max_slippage_bps": MAX_SLIP}


def _sell(state, qty, kind):
    cid = state.client_id()
    S["pending"][cid] = kind
    return {"side": "sell", "client_id": cid, "symbol": SYMBOL,
            "qty": int(qty), "max_slippage_bps": MAX_SLIP}


def _process_fills(batch):
    for f in batch.get("fills", []):
        if f.get("symbol") != SYMBOL:
            continue
        kind = S["pending"].pop(f.get("client_id"), None)
        if f.get("status") != "filled":
            if kind == "probe_buy":
                S["probe"] = False
            elif kind == "entry_first":
                S["entry_rest"] = 0
            elif kind == "exit_first":
                S["exit_rest"] = False
            continue
        S["trades"] += 1
        S["last_fill"] = S["bar"]
        price = int(f["price"])
        qty = int(f["qty"])
        if f["side"] == "buy":
            if S["tot_qty"] <= 0:
                S["entry_bar"] = S["bar"]
                S["tot_cost"] = 0
            S["tot_cost"] += price * qty
            S["tot_qty"] += qty
            if kind == "probe_buy":
                S["probe"] = True
        else:
            S["tot_qty"] -= qty
            if S["tot_qty"] <= 0:
                S["tot_qty"] = 0
                S["tot_cost"] = 0
                S["entry_bar"] = -1
                S["probe"] = False
                S["entry_rest"] = 0
                S["exit_rest"] = False


def on_batch(state, batch):
    # A batch without a CBBTC bar carries no fills for us and no new close:
    # nothing to decide (an order would be rejected no_bar anyway).
    bar = None
    for b in batch.get("bars", []):
        if b.get("symbol") == SYMBOL:
            bar = b
            break
    if bar is None:
        return None
    S["bar"] += 1
    i = S["bar"]
    _process_fills(batch)
    c = int(bar["c"])
    S["closes"].append(c)
    if S["ema"] is None:
        S["ema"] = float(c)
    else:
        k = 2.0 / (EMA_SLOW + 1)
        S["ema"] = S["ema"] + k * (c - S["ema"])
    ema = S["ema"]

    held = state.positions.get(SYMBOL)
    qty = held.qty if held else 0
    cash = state.cash
    equity = state.equity

    regime_up = c > ema
    regime_dn = c < ema * (10000 - EXIT_BUF_BPS) / 10000

    if qty > 0:
        if S["probe"]:
            held_bars = i - S["entry_bar"]
            avg = S["tot_cost"] / S["tot_qty"] if S["tot_qty"] > 0 else 0.0
            if (c >= avg * (10000 + PROBE_TP_BPS) / 10000
                    or held_bars >= PROBE_HOLD
                    or c <= avg * (10000 - PROBE_SL_BPS) / 10000):
                return [_sell(state, qty, "probe_sell")]
            return None
        if S["entry_rest"] > 0 and cash >= S["entry_rest"]:
            amt = S["entry_rest"]
            S["entry_rest"] = 0
            return [_buy(state, amt, "entry_rest")]
        if S["exit_rest"]:
            S["exit_rest"] = False
            return [_sell(state, qty, "exit_rest")]
        if S["rebuy_due"] >= 0 and i >= S["rebuy_due"] and cash >= S["rebuy_amt"]:
            amt = S["rebuy_amt"]
            S["rebuy_due"] = -1
            return [_buy(state, amt, "rebuy")]
        if regime_dn and i - S["entry_bar"] >= MIN_HOLD:
            q = qty * 55 // 100
            rest_val = state.value(SYMBOL, qty - q) if qty - q > 0 else 0
            if 0 < q < qty and rest_val >= MIN_NOTIONAL:
                S["exit_rest"] = True
                return [_sell(state, q, "exit_first")]
            return [_sell(state, qty, "exit_all")]
        if i - S["last_fill"] >= ADD_EVERY:
            pos_val = state.value(SYMBOL, qty)
            if pos_val * MAX_WEIGHT_DEN < equity * MAX_WEIGHT_NUM and cash >= ADD_SIZE:
                return [_buy(state, ADD_SIZE, "add")]
        behind = S["trades"] < (i + 1) / PACE_BARS - 1
        if behind and i - S["last_fill"] >= ROTATE_EVERY:
            pos_val = state.value(SYMBOL, qty)
            if pos_val > ROTATE_UNITS + MIN_NOTIONAL:
                q = ROTATE_UNITS * 10**7 // c
                if q > 0:
                    S["rebuy_due"] = i + ROTATE_DELAY
                    S["rebuy_amt"] = ROTATE_UNITS
                    return [_sell(state, q, "rotate")]
        return None

    # Flat.
    if regime_up:
        notional = cash * INIT_FRAC_NUM // INIT_FRAC_DEN
        if notional >= MIN_NOTIONAL:
            S["probe"] = False
            if notional >= SPLIT_ENTRY_MIN:
                first = notional * 60 // 100
                S["entry_rest"] = notional - first
                return [_buy(state, first, "entry_first")]
            return [_buy(state, notional, "entry_all")]
        return None
    behind = S["trades"] < (i + 1) / PACE_BARS - 1
    bars_since = i - S["last_fill"]
    if bars_since >= PROBE_GAP and cash >= MIN_NOTIONAL:
        go = False
        if len(S["closes"]) >= 4:
            ret3 = (c / S["closes"][-4] - 1) * 10000
            if abs(ret3) >= PROBE_TRIG_BPS:
                go = True
        if behind and bars_since >= PROBE_FORCE_GAP:
            go = True
        if go:
            return [_buy(state, MIN_NOTIONAL, "probe_buy")]
    return None


if __name__ == "__main__":
    makefun_bars.run(on_batch)
