"""Paper broker: long/flat, 0.1% fee, starts 10k USDT. PnL gross and net of signal cost."""
from collections import deque

MAX_TRADES = 2000     # bounded history; aggregates below stay exact for the whole run
MAX_CURVE = 5000


class PaperBroker:
    def __init__(self, cash=10_000.0, fee=0.001):
        self.cash0, self.cash, self.qty, self.fee = cash, cash, 0.0, fee
        self.entry = 0.0
        self.kas_spent = 0.0
        self.trades = deque(maxlen=MAX_TRADES)
        self.curve = deque(maxlen=MAX_CURVE)
        self.n_trades = self.n_sells = self.n_wins = 0       # running aggregates (not affected by trimming)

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
            self.n_trades += 1
        elif action == "SELL" and self.qty > 0:
            proceeds = self.qty * price * (1 - self.fee)
            pnl = proceeds - self.qty * self.entry
            self.trades.append({"side": "SELL", "price": price, "qty": self.qty, "pnl": pnl})
            self.n_trades += 1
            self.n_sells += 1
            self.n_wins += pnl > 0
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
        return {"equity": e, "pnl_gross": e - self.cash0, "signal_cost_usd": cost, "pnl_net": e - self.cash0 - cost,
                "qty": self.qty, "cash": self.cash, "trades": self.n_trades,
                "win_rate": (self.n_wins / self.n_sells) if self.n_sells else None}
