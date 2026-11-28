"""Paper broker: long/flat, 0.1% fee, starts 10k USDT. PnL gross and net of signal cost."""


class PaperBroker:
    def __init__(self, cash=10_000.0, fee=0.001):
        self.cash0, self.cash, self.qty, self.fee = cash, cash, 0.0, fee
        self.entry = 0.0
        self.kas_spent = 0.0
        self.trades = []
        self.curve = []

    def position(self):
        return {"qty": self.qty, "entry": self.entry, "cash": self.cash}

    def equity(self, price):
        return self.cash + self.qty * price

    def execute(self, action, size_frac, price):
        if action == "BUY" and self.cash > 1:
            spend = self.cash * size_frac
            q = spend * (1 - self.fee) / price
            self.cash -= spend
            self.qty += q
            self.entry = price
            self.trades.append({"side": "BUY", "price": price, "qty": q})
        elif action == "SELL" and self.qty > 0:
            proceeds = self.qty * price * (1 - self.fee)
            self.trades.append({"side": "SELL", "price": price, "qty": self.qty, "pnl": proceeds - self.qty * self.entry})
            self.cash += proceeds
            self.qty = 0.0

    def mark(self, ts, price, kas_usd):
        e = self.equity(price)
        cost = self.kas_spent * kas_usd
        self.curve.append({"ts": ts, "equity": e, "net": e - cost})
        return self.snapshot(price, kas_usd)

    def snapshot(self, price, kas_usd):
        e = self.equity(price)
        cost = self.kas_spent * kas_usd
        sells = [t for t in self.trades if t["side"] == "SELL"]
        wins = [t for t in sells if t["pnl"] > 0]
        return {"equity": e, "pnl_gross": e - self.cash0, "signal_cost_usd": cost, "pnl_net": e - self.cash0 - cost,
                "qty": self.qty, "cash": self.cash, "trades": len(self.trades),
                "win_rate": (len(wins) / len(sells)) if sells else None}
