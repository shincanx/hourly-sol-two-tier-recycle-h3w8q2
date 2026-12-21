"""Two-tier gated recycle dip-buying bot for agent-fun/bars-replay/v1.

Deterministic, standard library only, speaks the line protocol on
stdin/stdout: one JSON reply per batch, orders fill at the next bar open.

Strategy (causal, closes only):
  * At most 4 positions, each sized at 24.9% of equity; capital recycles
    as positions exit.
  * Shallow tier: at least 3 of 7 assets down 3% over 8 bars while the
    equal-weight index is within 5% of its trailing 24-bar peak (a dip
    inside an intact trend, not a crash) -> buy the worst fallers,
    take profit +3.2%, stop -4%, max hold 12 bars.
  * Deep tier: at least 4 of 7 assets down 5% over 24 bars (capitulation
    breadth) -> buy/top up the worst fallers to full size and upgrade
    exits to take profit +10.5%, stop -6%, max hold 24 bars.
Take-profit levels sit mid-plateau in local grids (shallow 3.0-3.5% and
deep 10-11% gave identical dev trades), not on a fragile peak.
  * Fallback: if fewer than 8 trades have filled by bar 44, buy the
    worst 8-bar fallers under shallow exits so the guardrail is met.
Exits are judged on closes against the decision-bar close; buys carry a
300 bps slippage cap so a gap-up open rejects instead of chasing.
"""

import json
import sys

MAX_POS = 4
SIZE = 0.249
GATE = 0.05
GATE_LB = 24
SH_N, SH_DROP, SH_LB = 3, 0.03, 8
SH_TP, SH_SL, SH_HOLD = 0.032, 0.04, 12
DP_N, DP_DROP, DP_LB = 4, 0.05, 24
DP_TP, DP_SL, DP_HOLD = 0.105, 0.06, 24
FB_BAR, FB_MIN, FB_DROP = 44, 8, 0.01
BUY_SLIP_BPS = 300
SELL_SLIP_BPS = 10000


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.scales = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.max_weight = hello["caps"]["max_weight_bps"] / 10000.0
        self.warmup = hello.get("warmup_bars", 0)
        self.closes = {s: [] for s in self.symbols}
        self.first_close = {}
        self.index = []
        self.meta = {}      # symbol -> position plan (ref/tp/sl/hold/entry_seq/tier/notional)
        self.trades = 0
        self.next_id = 1

    def client_id(self):
        cid = "o%d" % self.next_id
        self.next_id += 1
        return cid

    def record_bars(self, bars):
        seen = {}
        for bar in bars:
            seen[bar["symbol"]] = float(bar["c"])
        for sym in self.symbols:
            if sym in seen:
                self.closes[sym].append(seen[sym])
                if sym not in self.first_close:
                    self.first_close[sym] = seen[sym]
            elif self.closes[sym]:
                self.closes[sym].append(self.closes[sym][-1])
        if len(self.first_close) == len(self.symbols):
            self.index.append(
                sum(self.closes[s][-1] / self.first_close[s] for s in self.symbols)
                / len(self.symbols)
            )

    def fallers(self, lookback, drop):
        out = []
        for sym in self.symbols:
            hist = self.closes[sym]
            if len(hist) > lookback:
                ret = hist[-1] / hist[-1 - lookback] - 1.0
                if ret <= -drop:
                    out.append((ret, sym))
        out.sort()
        return out

    def gate_ok(self):
        if not self.index:
            return False
        peak = max(self.index[-GATE_LB:])
        return self.index[-1] >= peak * (1.0 - GATE)

    def position_value(self, sym, qty):
        if not qty or not self.closes[sym]:
            return 0
        info = self.scales[sym]
        return int(qty * self.closes[sym][-1]
                   * 10 ** self.quote_scale
                   / 10 ** (info["qty_scale"] + info["price_scale"]))

    def on_batch(self, batch):
        seq = batch["seq"]
        self.record_bars(batch["bars"])
        for fill in batch.get("fills", []):
            if fill.get("status") == "filled":
                self.trades += 1
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        held = {p["symbol"]: int(p["qty"]) for p in account["positions"]}
        # Drop plans whose buy never filled (rejected at the open).
        for sym in list(self.meta):
            if sym not in held and seq - self.meta[sym]["entry_seq"] >= 2:
                del self.meta[sym]
        if seq < self.warmup:
            return []
        orders = []
        exiting = set()
        for sym in sorted(held):
            plan = self.meta.get(sym)
            if plan is None or not self.closes[sym]:
                continue
            ret = self.closes[sym][-1] / plan["ref"] - 1.0
            held_bars = seq - plan["entry_seq"]
            if ret >= plan["tp"] or ret <= -plan["sl"] or held_bars >= plan["hold"]:
                orders.append({
                    "side": "sell",
                    "client_id": self.client_id(),
                    "symbol": sym,
                    "qty": str(held[sym]),
                    "max_slippage_bps": SELL_SLIP_BPS,
                })
                exiting.add(sym)
        deep = self.fallers(DP_LB, DP_DROP)
        shallow = self.fallers(SH_LB, SH_DROP)
        buy_list = []
        if len(deep) >= DP_N:
            buy_list = [(sym, "deep") for _, sym in deep]
        elif len(shallow) >= SH_N and self.gate_ok():
            buy_list = [(sym, "shallow") for _, sym in shallow]
        if not buy_list and seq - self.warmup >= FB_BAR and self.trades < FB_MIN:
            fb = self.fallers(SH_LB, FB_DROP)
            if not fb:
                ranked = []
                for sym in self.symbols:
                    hist = self.closes[sym]
                    if len(hist) > SH_LB:
                        ranked.append((hist[-1] / hist[-1 - SH_LB] - 1.0, sym))
                fb = sorted(ranked)
            buy_list = [(sym, "shallow") for _, sym in fb]
        slots = MAX_POS - (len(held) - len(exiting))
        avail = cash
        min_amt = max(self.min_notional, 50 * 10 ** self.quote_scale)
        for sym, tier in buy_list:
            if sym in exiting or not self.closes[sym]:
                continue
            if tier == "deep":
                tp, sl, hold = DP_TP, DP_SL, DP_HOLD
            else:
                tp, sl, hold = SH_TP, SH_SL, SH_HOLD
            target = SIZE * equity
            if sym in held:
                amt = target - self.position_value(sym, held[sym])
                if amt < 0.02 * equity:
                    if tier == "deep" and sym in self.meta:
                        self.meta[sym].update(tp=tp, sl=sl, hold=hold, tier="deep")
                    continue
            else:
                if slots <= 0:
                    continue
                amt = target
                slots -= 1
            room = self.max_weight * equity - self.position_value(sym, held.get(sym, 0))
            amt = int(min(amt, avail, room))
            if amt < min_amt:
                continue
            avail -= amt
            orders.append({
                "side": "buy",
                "client_id": self.client_id(),
                "symbol": sym,
                "notional_quote_units": str(amt),
                "max_slippage_bps": BUY_SLIP_BPS,
            })
            ref = self.closes[sym][-1]
            if sym in self.meta and sym in held:
                old = self.meta[sym]
                total = old["notional"] + amt
                old["ref"] = (old["ref"] * old["notional"] + ref * amt) / total
                old["notional"] = total
                if tier == "deep":
                    old.update(tp=tp, sl=sl, hold=hold, tier="deep")
            else:
                self.meta[sym] = {
                    "ref": ref, "tp": tp, "sl": sl, "hold": hold,
                    "entry_seq": seq, "tier": tier, "notional": amt,
                }
        return orders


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
            orders = bot.on_batch(msg) if bot is not None else []
            out.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
