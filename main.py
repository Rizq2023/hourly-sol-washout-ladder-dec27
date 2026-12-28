#!/usr/bin/env python3
"""Washout dip ladder with cash reserve for hourly SOL/USDC bars-replay.

Protocol agent-fun/bars-replay/v1: newline JSON on stdin (hello, batch...,
done); one reply per batch on stdout echoing seq, orders decided on a bar
fill at the next bar's open. Deterministic, standard library only.

Strategy, from the measured lesson of earlier hourly finals (washout /
dip-buy mean reversion with cash first beat momentum breadth):
- Cash is the default. Capital is only deployed into a washout: an asset
  down hard over 24h and trading well under its 24h mean.
- Entries are a ladder: a first tranche on the washout, further tranches
  only if price falls further, so average cost improves into capitulation
  instead of catching the whole knife at once.
- A cash reserve is always kept unless the washout is market-wide, so a
  deeper flush later in the 72h window can still be bought.
- A small trend core rides confirmed strength so a rising window (where
  buy-and-hold is the bar to beat) is not watched from cash.
- Exits slide: take profit in steps, trail the peak, hard stop if the
  washout keeps falling through the last ladder rung.
"""
import json
import sys

# --- strategy constants (fractions of equity unless noted) ---
RESERVE = 0.10            # cash kept back except in a market-wide washout
RESERVE_DEEP = 0.05       # reserve when breadth of washout is extreme
MAX_WEIGHT = 0.22         # per-symbol cap (harness cap is 0.25)
TRANCHE = (0.16, 0.10, 0.08)   # ladder rung sizes
WASHOUT_24H = -0.04       # 24h return that arms a first rung
WASHOUT_DEEP = -0.10      # 24h return that arms a bigger first rung
BELOW_MEAN = -0.015        # price vs 24h mean required for a rung
RUNG_STEP = -0.03        # further fall from last rung price for next rung
TREND_24H = 0.06          # confirmed strength for the trend core
TREND_SIZE = 0.05
TAKE_PROFIT = ((0.03, 0.5), (0.07, 1.0))  # (gain vs cost, fraction sold)
TRAIL = -0.035            # sell all if price falls this far from peak
STOP = -0.07              # hard stop vs average cost
BUY_SLIP_BPS = 1500
SELL_SLIP_BPS = 3000
MIN_NOTIONAL = 1_000_000  # quote units (1 USDC), harness minimum
# High-beta names carry the bounce; low-beta names get smaller rungs.
# Dev grade-local: beta weighting lifted net from +72.55 to +333.57 USDC
# with 0 rejected orders; beta 1.4 rejected 32 orders at the weight cap.
BETA = {"FARTCOIN": 1.25, "POPCAT": 1.25, "WIF": 1.25, "RAY": 1.0,
        "SOL": 0.6, "WETH": 0.6, "JITOSOL": 0.4}


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}       # symbol -> (qty, cost_quote_units)
        self.closes = {s: [] for s in self.symbols}   # float prices
        self.latest = {}          # symbol -> bar dict
        self.rungs = {}           # symbol -> list of rung prices (float)
        self.peak = {}            # symbol -> highest close since entry
        self.trend = set()        # symbols held as trend core
        self.tp_done = {}         # symbol -> highest take-profit level taken
        self.warmup = int(hello.get("warmup_bars", 0) or 0)
        self.seq = -1
        self.next_id = 1

    # --- helpers ---
    def price(self, symbol, raw):
        s = self.symbols[symbol]
        return int(raw) / (10 ** s["price_scale"])

    def value(self, symbol, qty):
        bar = self.latest.get(symbol)
        if bar is None:
            return 0
        s = self.symbols[symbol]
        return qty * int(bar["c"]) * 10 ** self.quote_scale // 10 ** (
            s["qty_scale"] + s["price_scale"])

    def ret(self, symbol, bars):
        h = self.closes[symbol]
        if len(h) <= bars or h[-1 - bars] <= 0:
            return None
        return h[-1] / h[-1 - bars] - 1.0

    def mean(self, symbol, bars):
        h = self.closes[symbol][-bars:]
        return sum(h) / len(h) if h else None

    def order_id(self):
        cid = "o%d" % self.next_id
        self.next_id += 1
        return cid

    def buy(self, orders, symbol, notional):
        notional = int(notional)
        if notional < MIN_NOTIONAL:
            return 0
        orders.append({
            "side": "buy", "client_id": self.order_id(), "symbol": symbol,
            "notional_quote_units": str(notional),
            "max_slippage_bps": BUY_SLIP_BPS,
        })
        return notional

    def sell(self, orders, symbol, qty):
        qty = int(qty)
        if qty <= 0:
            return
        orders.append({
            "side": "sell", "client_id": self.order_id(), "symbol": symbol,
            "qty": str(qty), "max_slippage_bps": SELL_SLIP_BPS,
        })

    # --- main decision ---
    def on_batch(self, batch):
        self.seq = batch["seq"]
        for bar in batch.get("bars", []):
            sym = bar["symbol"]
            if sym in self.symbols:
                self.latest[sym] = bar
                self.closes[sym].append(self.price(sym, bar["c"]))
        acct = batch.get("account", {})
        self.cash = int(acct.get("cash_quote_units", self.cash))
        self.equity = int(acct.get("equity_quote_units", self.equity))
        self.positions = {
            p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
            for p in acct.get("positions", [])
        }
        if self.seq < self.warmup:
            return []
        orders = []
        self.exits(orders)
        self.entries(orders)
        cap = int(self.hello.get("caps", {}).get("max_orders_per_bar", 16))
        return orders[:cap]

    def exits(self, orders):
        for sym in sorted(self.positions):
            qty, cost = self.positions[sym]
            h = self.closes.get(sym) or []
            if not h or qty <= 0 or cost <= 0:
                continue
            px = h[-1]
            self.peak[sym] = max(self.peak.get(sym, px), px)
            val = self.value(sym, qty)
            gain = val / cost - 1.0 if cost else 0.0
            from_peak = px / self.peak[sym] - 1.0 if self.peak.get(sym) else 0.0
            r24 = self.ret(sym, 24)
            # Hard stop and trailing stop: whole position out.
            if gain <= STOP or (gain > 0.02 and from_peak <= TRAIL):
                self.sell(orders, sym, qty)
                self.rungs.pop(sym, None)
                self.peak.pop(sym, None)
                self.trend.discard(sym)
                self.tp_done.pop(sym, None)
                continue
            # Sliding take-profit: each level taken once per position.
            sold = False
            for level, frac in TAKE_PROFIT:
                if gain >= level and self.tp_done.get(sym, -1.0) < level:
                    self.tp_done[sym] = level
                    self.sell(orders, sym, qty if frac >= 1.0 else qty // 2)
                    sold = True
                    if frac >= 1.0:
                        self.rungs.pop(sym, None)
                        self.peak.pop(sym, None)
                        self.trend.discard(sym)
                        self.tp_done.pop(sym, None)
                    break
            if sold:
                continue
            # Trend core that lost its trend: leave.
            if sym in self.trend and r24 is not None and r24 < 0.0:
                self.sell(orders, sym, qty)
                self.trend.discard(sym)
                self.peak.pop(sym, None)
                self.tp_done.pop(sym, None)

    def entries(self, orders):
        if self.equity <= 0:
            return
        # Breadth of the washout decides how much reserve to keep.
        washed = 0
        signals = []
        for sym in sorted(self.symbols):
            h = self.closes[sym]
            if len(h) < 13:
                continue
            r24 = self.ret(sym, 24)
            r12 = self.ret(sym, 12)
            r = r24 if r24 is not None else r12
            if r is None:
                continue
            m = self.mean(sym, 24)
            below = h[-1] / m - 1.0 if m else 0.0
            if r <= WASHOUT_24H:
                washed += 1
            signals.append((r, sym, below))
        reserve = RESERVE_DEEP if washed >= 4 else RESERVE
        budget = self.cash - int(reserve * self.equity)
        if budget < MIN_NOTIONAL:
            return
        # Deepest washout first.
        signals.sort()
        for r, sym, below in signals:
            if budget < MIN_NOTIONAL:
                break
            held_qty, _ = self.positions.get(sym, (0, 0))
            held_val = self.value(sym, held_qty)
            room = int(MAX_WEIGHT * self.equity) - held_val
            if room < MIN_NOTIONAL:
                continue
            if held_val < 0.02 * self.equity and self.tp_done.get(sym, -1.0) >= 0:
                self.rungs.pop(sym, None)
                self.tp_done.pop(sym, None)
            rungs = self.rungs.setdefault(sym, [])
            px = self.closes[sym][-1]
            if r <= WASHOUT_24H and below <= BELOW_MEAN:
                if not rungs:
                    size = TRANCHE[0] * (1.4 if r <= WASHOUT_DEEP else 1.0)
                elif len(rungs) < len(TRANCHE) and px <= rungs[-1] * (1 + RUNG_STEP):
                    size = TRANCHE[len(rungs)]
                else:
                    continue
                spend = min(int(size * BETA.get(sym, 1.0) * self.equity), room, budget)
                spent = self.buy(orders, sym, spend)
                if spent:
                    rungs.append(px)
                    self.peak[sym] = max(self.peak.get(sym, px), px)
                    budget -= spent
            elif r >= TREND_24H and held_qty == 0 and sym not in self.trend:
                # Trend core: only with breadth not in washout.
                if washed >= 3:
                    continue
                spend = min(int(TREND_SIZE * self.equity), room, budget)
                spent = self.buy(orders, sym, spend)
                if spent:
                    self.trend.add(sym)
                    self.peak[sym] = px
                    budget -= spent


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg) if bot else []
            out.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
