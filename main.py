"""Hourly Solana bars bot: multi-symbol 6h+24h trend, 20% cap, symmetric +-5% exits.

Protocol: agent-fun/bars-replay/v1 via the vendored makefun_bars shim.
Orders decided on bar k fill at bar k+1 open, so every signal here uses only
closes already seen. Deterministic: no clock, no environment, no randomness.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- strategy constants -------------------------------------------------------
FAST = 6            # fast trend lookback (hours)
SLOW = 24           # slow trend lookback (hours)
MIN_HISTORY = 3     # bars needed before a symbol can be ranked
ENTRY_FAST_MIN = 0.008   # 6h return must clear +0.8% to open
ENTRY_SLOW_MIN = 0.02    # regime filter: 24h return must clear +2% to open
EXIT_FAST = -0.010       # 6h return below -1% breaks the trend: exit
TAKE_PROFIT = 0.05       # symmetric exits around the entry close
STOP_LOSS = -0.05
POSITION_CAP = 0.20      # at most 20% of equity per position
WEAK_CAP = 0.12          # marginal signals get a smaller slice
STRONG_SCORE = 0.03      # blended trend above +3% earns the full cap
KNIFE_DROP = -0.025      # skip entries right after a >2.5% single-bar drop
MAX_POSITIONS = 5
MIN_HOLD_BARS = 4        # avoid fee churn on hourly noise
COOLDOWN_BARS = 3        # rest a symbol after an exit
MAX_IMPACT_BPS = 120     # shrink/skip buys whose pool impact is too dear
SLIPPAGE_BPS = 500       # fill tolerance vs latest close (impact + hourly move)
DD_GUARD = 0.12          # flatten and pause if equity draws down 12% from peak
DD_PAUSE_BARS = 6
LAST_ENTRY_BAR = 66      # final window is 72 bars: no fresh risk at the tail
FALLBACK_BAR = 24        # by here, force activity if trades look too few
FALLBACK_MIN_ORDERS = 8  # guardrail is 8 trades; keep a margin

history = {}        # symbol -> list of closes (floats, scaled price units)
entry_close = {}    # symbol -> close when the buy was decided
entry_bar = {}      # symbol -> traded-bar index of the buy decision
cooldown_until = {} # symbol -> traded-bar index before which not to re-enter
peak_equity = 0
pause_until = -1
orders_sent = 0


def ret(closes, lookback):
    """Return over `lookback` bars, or since the first close if shorter."""
    if len(closes) < 2:
        return 0.0
    base = closes[-1 - lookback] if len(closes) > lookback else closes[0]
    if base <= 0:
        return 0.0
    return closes[-1] / base - 1.0


def score(closes):
    """Blend fast and slow trend; fast dominates so entries stay timely."""
    return 0.6 * ret(closes, FAST) + 0.4 * ret(closes, SLOW)


def sized_buy(state, symbol, budget):
    """Buy order for `budget`, shrunk until pool impact is acceptable."""
    amount = int(budget)
    room = state.weight_room(symbol)
    if amount > room:
        amount = room
    if amount > state.cash:
        amount = state.cash
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    while amount >= min_notional:
        impact = state.impact_bps(symbol, amount)
        if impact is None or impact <= MAX_IMPACT_BPS:
            return {"side": "buy", "symbol": symbol,
                    "notional_quote_units": amount,
                    "max_slippage_bps": SLIPPAGE_BPS}
        amount //= 2
    return None


def on_batch(state, batch):
    global peak_equity, pause_until, orders_sent
    traded = state.seq - state.warmup_bars

    for bar in batch["bars"]:
        history.setdefault(bar["symbol"], []).append(float(bar["c"]))

    if state.warming_up:
        return []

    if state.equity > peak_equity:
        peak_equity = state.equity

    orders = []
    held = set(state.positions.keys())

    # Drawdown guardrail: protect the 25% max-drawdown limit with room to spare.
    if peak_equity > 0 and state.equity < peak_equity * (1.0 - DD_GUARD) and held:
        for symbol in sorted(held):
            orders.append({"side": "sell", "symbol": symbol,
                           "qty": state.positions[symbol].qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cooldown_until[symbol] = traded + DD_PAUSE_BARS
            entry_close.pop(symbol, None)
            entry_bar.pop(symbol, None)
        pause_until = traded + DD_PAUSE_BARS
        peak_equity = state.equity
        orders_sent += len(orders)
        return orders

    # --- exits first: symmetric +-5%, or a broken fast trend -----------------
    for symbol in sorted(held):
        closes = history.get(symbol, [])
        if not closes:
            continue
        since_entry = closes[-1] / entry_close[symbol] - 1.0 if symbol in entry_close else 0.0
        age = traded - entry_bar.get(symbol, traded)
        trend_broken = ret(closes, FAST) < EXIT_FAST and age >= MIN_HOLD_BARS
        if since_entry >= TAKE_PROFIT or since_entry <= STOP_LOSS or trend_broken:
            orders.append({"side": "sell", "symbol": symbol,
                           "qty": state.positions[symbol].qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cooldown_until[symbol] = traded + COOLDOWN_BARS
            entry_close.pop(symbol, None)
            entry_bar.pop(symbol, None)
            held.discard(symbol)

    # --- entries: rank every symbol by blended trend --------------------------
    if traded <= LAST_ENTRY_BAR and traded >= pause_until and len(held) < MAX_POSITIONS:
        ranked = []
        for symbol, closes in history.items():
            if len(closes) < MIN_HISTORY or symbol in held:
                continue
            if traded < cooldown_until.get(symbol, -1):
                continue
            ranked.append((score(closes), symbol))
        ranked.sort(key=lambda item: (-item[0], item[1]))

        slots = MAX_POSITIONS - len(held)
        cash_left = state.cash
        for _, symbol in ranked:
            if slots <= 0 or cash_left <= 0:
                break
            closes = history[symbol]
            strong = ret(closes, FAST) >= ENTRY_FAST_MIN and ret(closes, SLOW) >= ENTRY_SLOW_MIN
            # Fallback: the guardrail needs 8 trades; if activity is behind
            # schedule, take the best-ranked symbol even on a softer signal.
            fallback = traded >= FALLBACK_BAR and orders_sent + len(orders) < FALLBACK_MIN_ORDERS
            if not strong and not fallback:
                continue
            if ret(closes, 1) <= KNIFE_DROP and not fallback:
                continue  # let a sharp hourly drop settle before buying it
            cap = POSITION_CAP if score(closes) >= STRONG_SCORE else WEAK_CAP
            budget = min(state.equity * cap, cash_left)
            order = sized_buy(state, symbol, budget)
            if order is None:
                continue
            orders.append(order)
            cash_left -= order["notional_quote_units"]
            entry_close[symbol] = closes[-1]
            entry_bar[symbol] = traded
            slots -= 1

    orders_sent += len(orders)
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
