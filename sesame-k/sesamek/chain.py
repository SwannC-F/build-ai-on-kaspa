"""ChainAdapter: MockChain (in-memory) and KaspaTN10 (real, kaspa==2.1.0 SDK + REST verify).
Interface (all async): pay(to, sompi, payload)->txid, get_tx(txid)->dict|None, anchor(payload)->txid, balance()->sompi.
get_tx -> {"txid","outputs":[{"addr","sompi"}],"payload":bytes,"accepted":bool}

Hardening (KASPA_DEEP_ANALYSIS section 4):
- fee rate = max(get_fee_estimate, floor sompi/gram), never hardcoded.
- KIP-9 storage mass (measured offline with the SDK, formula below matches it): a payment WITH change has storage
  mass ~ C*(1/pay + 1/change - 1/input), C = 1e12 sompi; the standard limit is 100_000. So a 0.01 KAS payment with
  change is ~1_000_000 and is rejected, while the same payment as a 1-in/1-out tx with NO change is ~6_000.
  Hence exact pre-split UTXOs (price + fee) and pays that are exactly one tx; change only if it passes the mass check.
- Offline-verified (SDK Generator, no network): 1-in/1-out compute mass = 1624 + 2*payload_len, fee = mass*rate;
  a leftover change that would exceed the storage-mass limit is silently ABSORBED into the fee by the generator
  (30M input, 25M pay -> 5M fee!), so every built tx is checked against max_fee_sompi before signing.
- UNTESTED until funded (marked UNTESTED below): get_fee_estimate parsing, RPC UTXO entry shape, submit, wRPC lookup.
"""
import asyncio
import hashlib
import math
import re
import time
from dataclasses import dataclass, field

import httpx

from .config import SOMPI, guard_address

KIP9_C = 10 ** 12                 # storage mass constant (sompi); formula verified against SDK calculate_storage_mass
MAX_STANDARD_MASS = 100_000       # == kaspa.maximum_standard_transaction_mass() (checked in tests when SDK present)
BASE_MASS_1IN1OUT = 1624          # compute mass, 1 P2PK input, 1 P2PK output, empty payload (SDK-measured)
MASS_PER_PAYLOAD_BYTE = 2
FEE_FLOOR = 100.0                 # sompi/gram default floor (deep analysis section 4)
PENDING_TTL = 30.0                # seconds a just-spent outpoint is excluded locally (node UTXO view may lag)


class ChainError(Exception):
    pass


_TXID = re.compile(r"^[0-9a-f]{64}$")
_MOCK_TXID = re.compile(r"^mock_[0-9a-f]{32}$")


def valid_txid(txid, mode="testnet") -> bool:
    """Real TN10 txids are exactly 64 lowercase hex chars; mock txids (mock mode only) are mock_ + 32 hex."""
    if not isinstance(txid, str):
        return False
    return bool(_TXID.match(txid) or (mode == "mock" and _MOCK_TXID.match(txid)))


# ---------------------------------------------------------------- pure helpers (no network, no SDK)

def storage_mass(inputs, outputs) -> int:
    """KIP-9 storage mass: C*(sum 1/out - sum 1/in), floored at 0. Matches SDK calculate_storage_mass (+-2)."""
    o = sum(KIP9_C / v for v in outputs if v > 0)
    i = sum(KIP9_C / v for v in inputs if v > 0)
    return max(0, int(round(o - i)))


def est_mass_1in1out(payload_len: int) -> int:
    return BASE_MASS_1IN1OUT + MASS_PER_PAYLOAD_BYTE * int(payload_len)


def est_fee(payload_len: int, rate: float) -> int:
    """Fee of a 1-in/1-out tx at `rate` sompi/gram (SDK-measured: 36 B payload -> 1696 g -> 169_600 at 100)."""
    return int(math.ceil(est_mass_1in1out(payload_len) * float(rate)))


def fee_rate_from_estimate(est, bucket="normal", floor=FEE_FLOOR) -> float:
    """max(node fee estimate, floor). `est` is RpcFeeEstimate ({priorityBucket, normalBuckets, lowBuckets} with
    {feerate, estimatedSeconds}; accepts the response wrapper {"estimate": ...} too). Missing/garbled -> floor."""
    try:
        if isinstance(est, dict) and "estimate" in est:
            est = est["estimate"]
        if bucket == "priority":
            b = est["priorityBucket"]
        else:
            lst = est["normalBuckets"] if bucket == "normal" else est["lowBuckets"]
            b = lst[0]
        r = float(b.get("feerate", b.get("feeRate", 0)))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        r = 0.0
    return max(float(floor), r)


def exact_input_value(price_sompi: int, payload_len: int, rate: float, headroom: float = 1.2) -> int:
    """Value of a pre-split UTXO that pays `price` as 1-in/1-out with no change: price + headroom * fee."""
    return int(price_sompi) + int(math.ceil(est_fee(payload_len, rate) * max(1.0, headroom)))


def _get(e, *names):
    for n in names:
        if isinstance(e, dict):
            if n in e:
                return e[n]
        elif hasattr(e, n):
            return getattr(e, n)
    return None


def entry_amount(e) -> int:
    """Amount of a UTXO entry: RPC dict ({utxoEntry:{amount}}), flat dict, or SDK UtxoEntryReference. UNTESTED live."""
    inner = _get(e, "utxoEntry", "entry")
    v = _get(inner, "amount") if inner is not None else None
    if v is None:
        v = _get(e, "amount")
    if v is None:
        raise ChainError("unrecognised UTXO entry shape (no amount)")
    return int(v)


def entry_key(e) -> str:
    op = _get(e, "outpoint")
    if op is not None and not isinstance(op, dict) and hasattr(op, "to_dict"):
        op = op.to_dict()
    if isinstance(op, dict):
        return f"{op.get('transactionId', op.get('transaction_id', '?'))}:{op.get('index', '?')}"
    return str(op if op is not None else id(e))


@dataclass
class Plan:
    entry: object
    mode: str                 # "exact" | "change"
    amount: int
    est_fee: int
    est_storage_mass: int
    change: int = 0


def plan_pay(entries, sompi, payload_len, rate, *, min_change=20_000_000, exact_slack=500_000,
             max_mass=MAX_STANDARD_MASS, exclude=(), max_fee=5_000_000) -> list:
    """Ordered candidate UTXOs for ONE 1-input tx paying `sompi`.
    1) exact: price+fee <= amount <= price+fee+slack -> no change output (best, smallest first);
    2) change: change >= min_change AND storage mass of [pay, change] <= max_mass AND fee <= max_fee (smallest first).
    A UTXO that is neither is never planned: the caller must split first (error says so). Pure function."""
    fee = est_fee(payload_len, rate)
    need = int(sompi) + fee
    rows = sorted(((entry_amount(e), e) for e in entries if entry_key(e) not in exclude), key=lambda r: r[0])
    out = []
    for a, e in rows:
        if need <= a <= need + exact_slack:
            out.append(Plan(e, "exact", a, fee, storage_mass([a], [sompi])))
    for a, e in rows:
        if need <= a <= need + exact_slack:
            continue
        # With change the node charges rate * max(compute mass, storage mass) (SDK-measured: 0.25 KAS from a 5 KAS
        # input -> storage mass 40_105 -> fee 4_010_500 at 100/g). Iterate once: fee depends on the change size.
        fee_c, ch = fee, a - need
        for _ in range(2):
            if ch <= 0:
                break
            sm = storage_mass([a], [sompi, ch])
            fee_c = int(math.ceil(max(est_mass_1in1out(payload_len), sm) * rate))
            ch = a - int(sompi) - fee_c
        if ch >= min_change and storage_mass([a], [sompi, ch]) <= max_mass and fee_c <= max_fee:
            out.append(Plan(e, "change", a, fee_c, storage_mass([a], [sompi, ch]), ch))
    return out


def min_exact_price(payload_len, rate, headroom=1.2, max_mass=MAX_STANDARD_MASS) -> int:
    """Smallest price (sompi) payable as a 1-in/1-out tx within the storage-mass limit, input = price + fee*headroom.
    At the 100 sompi/gram floor this is ~0.013 KAS: a 0.01 KAS price can NOT be paid on-chain (measured offline)."""
    lo, hi = 1, SOMPI
    while lo < hi:
        mid = (lo + hi) // 2
        if storage_mass([exact_input_value(mid, payload_len, rate, headroom)], [mid]) <= max_mass:
            hi = mid
        else:
            lo = mid + 1
    return lo


def plan_split_batches(input_amount, values, rate, *, max_mass=MAX_STANDARD_MASS, margin=0.9, max_outputs=50) -> list:
    """Batch `values` (output sompi) into txs so every tx keeps storage mass <= margin*max_mass (one tx with many
    small outputs is rejected: each 0.25 KAS output alone costs 40_000). The tx change feeds the next batch.
    Returns [{"outputs":[...], "change":int, "storage_mass":int, "input":int}]; raises ChainError if funds run out."""
    batches, remaining, cur = [], list(values), int(input_amount)
    while remaining:
        take, fee = [], 0
        while remaining:
            cand = take + [remaining[0]]
            fee_c = int(math.ceil((est_mass_1in1out(0) + 400 * len(cand)) * rate)) + 1
            ch = cur - sum(cand) - fee_c
            if ch <= 0 or len(cand) > max_outputs:
                break
            if storage_mass([cur], cand + [ch]) > max_mass * margin:
                break
            take, fee = cand, fee_c
            remaining.pop(0)
        if not take:
            raise ChainError("split impossible: input too small or output too small for the storage-mass limit")
        ch = cur - sum(take) - fee
        batches.append({"outputs": take, "change": ch, "fee": fee, "input": cur,
                        "storage_mass": storage_mass([cur], take + [ch])})
        cur = ch
    return batches


def _signal_prices(settings) -> set:
    prices = {int(round(v * SOMPI)) for v in {**settings.prices, **settings.v1_prices}.values()}
    prices.add(int(settings.anchor_sompi))
    if getattr(settings, "price_mode", "static") == "dynamic":     # dynamic brief price needs payable exact UTXOs too
        from .config import DYN_FRESH_MULT, MIN_TESTNET_PRICE_KAS
        prices.add(int(round(max(settings.v1_prices["brief"] * DYN_FRESH_MULT, MIN_TESTNET_PRICE_KAS) * SOMPI)))
    return prices


def infeasible_prices(settings, payload_len=36) -> list:
    """Prices (sompi) that cannot be paid on-chain at the fee floor: even 1-in/1-out exceeds the storage-mass limit."""
    lo = min_exact_price(payload_len, max(settings.fee_floor, 1.0), settings.fee_headroom)
    return sorted(p for p in _signal_prices(settings) if p < lo)


def default_split_values(settings, payload_len=36) -> list:
    """Exact UTXO values for every payable price this server charges (+ the anchor), split_per_price each.
    Prices below min_exact_price are skipped (see infeasible_prices)."""
    bad = set(infeasible_prices(settings, payload_len))
    vals = []
    for p in sorted(_signal_prices(settings) - bad):
        vals += [exact_input_value(p, payload_len, settings.fee_floor, settings.fee_headroom)] * settings.split_per_price
    return vals


def build_single_tx(entries, me, to, sompi, payload, rate, *, max_fee, min_change, mode, network="testnet-10"):
    """Build (unsigned) EXACTLY ONE transaction with the SDK generator; no network. Returns (tx, info).
    Raises ChainError on: SDK error, != 1 tx, fee above max_fee (silent dust-burn guard), change too small, or a
    change output when mode == exact and the change is below min_change. Verified offline against the real SDK."""
    from kaspa import Address, PaymentOutput, create_transactions
    try:
        res = create_transactions(network_id=network, entries=entries, change_address=Address(me),
                                  outputs=[PaymentOutput(Address(to), int(sompi))], payload=bytes(payload),
                                  priority_fee=0, fee_rate=float(rate))
    except ChainError:
        raise
    except Exception as ex:
        raise ChainError(f"cannot build tx: {ex}") from ex
    txs = res["transactions"]
    if len(txs) != 1:
        raise ChainError(f"expected exactly 1 transaction per pay/anchor, generator produced {len(txs)}")
    t = txs[0]
    fee, change, mass = int(t.fee_amount), int(t.change_amount), int(t.mass)
    if fee > max_fee:
        raise ChainError(f"refused: fee {fee} sompi exceeds MAX_FEE_SOMPI {max_fee}")
    if change and change < min_change:
        raise ChainError(f"refused: change {change} sompi below minimum {min_change}")
    if mode == "exact" and change:
        raise ChainError("exact UTXO unexpectedly produced a change output")
    info = {"mode": mode, "fee": fee, "mass": mass, "change": change, "fee_rate": float(rate),
            "inputs": 1, "outputs": 2 if change else 1,
            "storage_mass": storage_mass([entry_amount(entries[0])], [int(sompi)] + ([change] if change else []))}
    return t, info


class MockChain:
    """Same interface, realistic TN10 tx shapes. txids are prefixed mock_.
    Keeps a UTXO list. mock_strict_utxo=False (default): if no exact/change UTXO fits, falls back to legacy scalar
    accounting (mode "mock_legacy") so old flows keep working. True: same planner + storage-mass rules as testnet."""
    mode = "mock"

    def __init__(self, agent_addr, balance_kas=100.0, *, fee_floor=FEE_FLOOR, fee_headroom=1.2, min_change=20_000_000,
                 exact_slack=500_000, max_fee=5_000_000, strict=False):
        self.agent_addr = guard_address(agent_addr)
        self.txs: dict = {}
        self.tx_info: dict = {}
        self._n = 0
        self.fee_floor, self.fee_headroom = float(fee_floor), float(fee_headroom)
        self.min_change, self.exact_slack, self.max_fee, self.strict = min_change, exact_slack, max_fee, strict
        self._uid = 0
        self.utxos: list = [self._new_utxo(int(balance_kas * SOMPI))]
        self.last_tx_info: dict | None = None

    @property
    def fee(self):                       # fee of a typical 1-in/1-out SK1 tx at the floor rate (not hardcoded)
        return est_fee(36, self.fee_floor)

    @property
    def _bal(self):
        return sum(u["amount"] for u in self.utxos)

    def _new_utxo(self, amount):
        self._uid += 1
        return {"outpoint": {"transactionId": f"{self._uid:064x}", "index": 0}, "amount": int(amount)}

    async def fee_rate(self):
        return self.fee_floor

    async def _spend(self, to, sompi, payload):
        rate, plen = self.fee_floor, len(payload)
        plans = plan_pay(self.utxos, sompi, plen, rate, min_change=self.min_change, exact_slack=self.exact_slack,
                         max_fee=self.max_fee)
        fee = est_fee(plen, rate)
        if plans:
            p = plans[0]
            fee = p.amount - sompi if p.mode == "exact" else p.est_fee   # exact leftover is absorbed into the fee (SDK)
            self.utxos.remove(p.entry)
            if p.mode == "change":
                self.utxos.append(self._new_utxo(p.change))
            if to == self.agent_addr:
                self.utxos.append(self._new_utxo(sompi))
            info = {"mode": p.mode, "fee": fee, "mass": est_mass_1in1out(plen), "change": p.change,
                    "fee_rate": rate, "inputs": 1, "outputs": 2 if p.change else 1,
                    "storage_mass": p.est_storage_mass}
        elif self.strict:
            raise ChainError("no exact UTXO and no change-safe UTXO for this price: run split first (mock strict)")
        else:
            if sompi + fee > self._bal:
                raise ChainError("insufficient mock balance")
            need = sompi + fee
            self.utxos.sort(key=lambda u: u["amount"])
            u = next((u for u in self.utxos if u["amount"] >= need), None)
            if u is None:
                raise ChainError("insufficient mock balance")
            self.utxos.remove(u)
            if u["amount"] - need:
                self.utxos.append(self._new_utxo(u["amount"] - need))
            if to == self.agent_addr:
                self.utxos.append(self._new_utxo(sompi))
            info = {"mode": "mock_legacy", "fee": fee, "mass": est_mass_1in1out(plen), "change": u["amount"] - need,
                    "fee_rate": rate, "inputs": 1, "outputs": 2, "storage_mass": None}
        if fee > self.max_fee:
            raise ChainError(f"refused: fee {fee} sompi exceeds MAX_FEE_SOMPI {self.max_fee}")
        return info

    async def pay(self, to, sompi, payload: bytes):
        guard_address(to)
        if sompi + est_fee(len(payload), self.fee_floor) > self._bal:
            raise ChainError("insufficient mock balance")
        before = self._n
        info = await self._spend(to, int(sompi), bytes(payload))
        self._n += 1
        assert self._n == before + 1          # exactly one transaction per pay/anchor
        txid = "mock_" + hashlib.sha256(f"{self._n}:{time.time_ns()}".encode() + payload).hexdigest()[:32]
        self.txs[txid] = {"txid": txid, "outputs": [{"addr": to, "sompi": int(sompi)}], "payload": bytes(payload),
                          "accepted": True, "from": self.agent_addr}
        self.tx_info[txid] = self.last_tx_info = info
        await asyncio.sleep(0.05)  # mimic mempool latency
        return txid

    async def anchor(self, payload: bytes, sompi: int = 20_000_000):
        return await self.pay(self.agent_addr, sompi, payload)

    async def get_tx(self, txid):
        return self.txs.get(txid)

    async def utxo_list(self, limit=50):
        """Public view of the wallet UTXOs (outpoint + KAS). Never keys."""
        return [{"txid": u["outpoint"]["transactionId"], "index": u["outpoint"]["index"], "amount_kas": u["amount"] / SOMPI}
                for u in self.utxos[:limit]]

    async def balance(self):
        return self._bal

    async def split_utxos(self, values=None, settings=None):
        """Simulated split with the same batching rules as the real one. values: output sompi list."""
        if values is None:
            raise ChainError("mock split needs values (see default_split_values)")
        self.utxos.sort(key=lambda u: -u["amount"])
        big = self.utxos.pop(0)
        batches = plan_split_batches(big["amount"], list(values), self.fee_floor)
        for b in batches:
            self.utxos += [self._new_utxo(v) for v in b["outputs"]]
        self.utxos.append(self._new_utxo(batches[-1]["change"]))
        self._n += len(batches)
        return [f"mock_split_{i}" for i in range(len(batches))]

    async def close(self):
        pass


class KaspaTN10:
    """Real adapter. Everything that touches the network (fee estimate, UTXO fetch, submit, wRPC lookup) is UNTESTED
    until the agent address is funded (faucet); the pure planning/building logic is covered offline by tests."""
    mode = "testnet"

    def __init__(self, settings):
        self.s = settings
        self._rpc = None
        self._rest_lock = asyncio.Lock()
        self._rest_last = 0.0
        self._lock = asyncio.Lock()      # serialize sends: one tx at a time avoids UTXO double-spend
        self.http = httpx.AsyncClient(timeout=8)
        self._pending: dict = {}         # outpoint key -> monotonic time it was spent (node view may lag)
        self._fee_cache = (0.0, 0.0)     # (rate, monotonic ts)
        self.last_fee_source = "floor"
        self.last_tx_info: dict | None = None

    async def _client(self):
        from kaspa import Resolver, RpcClient
        if self._rpc is None or not self._rpc.is_connected:
            c = RpcClient(resolver=Resolver(), network_id="testnet-10")
            await c.connect()
            self._rpc = c
        return self._rpc

    async def fee_rate(self, c=None) -> float:
        """max(get_fee_estimate bucket, floor) sompi/gram. RPC failure -> floor (never 0). UNTESTED live."""
        rate, ts = self._fee_cache
        if rate and time.monotonic() - ts < 10:
            return rate
        floor = self.s.fee_floor
        try:
            c = c or await self._client()
            rate = fee_rate_from_estimate(await c.get_fee_estimate(), self.s.fee_bucket, floor)
            self.last_fee_source = "estimate" if rate > floor else "floor"
        except Exception:
            rate, self.last_fee_source = floor, "floor(rpc-error)"
        self._fee_cache = (rate, time.monotonic())
        return rate

    def _spendable(self, entries):
        now = time.monotonic()
        self._pending = {k: t for k, t in self._pending.items() if now - t < PENDING_TTL}
        return [e for e in entries if entry_key(e) not in self._pending]

    async def _send(self, to, sompi, payload):
        from kaspa import PrivateKey
        guard_address(to)
        async with self._lock:
            c = await self._client()
            me = self.s.agent_addr
            rate = await self.fee_rate(c)
            res = await c.get_utxos_by_addresses({"addresses": [me]})
            entries = self._spendable(res["entries"])
            if not entries:
                raise ChainError("agent address has no spendable UTXOs: fund it from the TN10 faucet")
            plans = plan_pay(entries, int(sompi), len(payload), rate, min_change=self.s.min_change_sompi,
                             exact_slack=self.s.exact_slack_sompi, max_fee=self.s.max_fee_sompi)
            if not plans:
                raise ChainError("no exact UTXO and no change-safe UTXO for this amount (KIP-9 storage mass): "
                                 "run `python -m sesamek.chain split` first")
            errs, built = [], None
            for p in plans:
                try:
                    cap = min(self.s.max_fee_sompi, p.est_fee + self.s.exact_slack_sompi) if p.mode == "exact" \
                        else self.s.max_fee_sompi
                    built = build_single_tx([p.entry], me, to, sompi, payload, rate, max_fee=cap,
                                            min_change=self.s.min_change_sompi, mode=p.mode)
                    used = p.entry
                    break
                except ChainError as ex:
                    errs.append(str(ex))
            if built is None:
                raise ChainError("; ".join(errs[:3]))
            t, info = built
            t.sign([PrivateKey(self.s.privkey)])
            txid = str(await t.submit(c))                  # UNTESTED until funded
            self._pending[entry_key(used)] = time.monotonic()
            info["fee_source"] = self.last_fee_source
            self.last_tx_info = info
            return txid

    async def pay(self, to, sompi, payload: bytes):
        return await self._send(to, sompi, payload)

    async def anchor(self, payload: bytes, sompi: int | None = None):
        return await self._send(self.s.agent_addr, int(sompi or self.s.anchor_sompi), payload)

    async def _get_tx_wrpc(self, txid):
        """Optional faster lookup (flag WRPC_VERIFY): node mempool entry, so zero-conf is visible before the REST
        indexer catches up. Mempool only -> accepted=False; a miss/error returns None and REST takes over.
        Field names follow kaspa .pyi (RpcMempoolEntry/RpcTransaction); UNTESTED until a real tx exists."""
        try:
            c = await self._client()
            r = await c.get_mempool_entry({"transactionId": txid, "includeOrphanPool": False,
                                           "filterTransactionPool": False})
            tx = r["mempoolEntry"]["transaction"]
            outs = [{"addr": ((o.get("verboseData") or {}).get("scriptPublicKeyAddress") or ""),
                     "sompi": int(o.get("value", 0))} for o in tx.get("outputs", [])]
            payload = bytes.fromhex(tx.get("payload") or "")
        except Exception:
            return None
        return {"txid": txid, "outputs": outs, "payload": payload, "accepted": False, "source": "wrpc-mempool"}

    async def get_tx(self, txid):
        """Default: REST GET /transactions/{txid}. With WRPC_VERIFY=1 the node mempool is tried first (UNTESTED).
        Field names VERIFY on first live tx (outputs[].script_public_key_address)."""
        if not valid_txid(txid, "testnet"):          # never put caller input into the URL path unvalidated
            return None
        if self.s.wrpc_verify:
            tx = await self._get_tx_wrpc(txid)
            if tx:
                return tx
        async with self._rest_lock:                  # <= 1 REST req/s to the public host, serialized
            gap = 1.0 - (time.monotonic() - self._rest_last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._rest_last = time.monotonic()
            try:
                r = await self.http.get(f"{self.s.rest}/transactions/{txid}")
            except httpx.HTTPError:
                return None
        if r.status_code != 200:
            return None
        j = r.json()
        outs = [{"addr": o.get("script_public_key_address", ""), "sompi": int(o.get("amount", 0))}
                for o in j.get("outputs", [])]
        pl = j.get("payload") or ""
        try:
            payload = bytes.fromhex(pl)
        except ValueError:
            payload = b""
        return {"txid": txid, "outputs": outs, "payload": payload, "accepted": bool(j.get("is_accepted"))}

    async def utxo_list(self, limit=50):
        """Public UTXO list of the agent address over REST (UNTESTED on a funded address: shape from api docs
        [{outpoint:{transactionId,index}, utxoEntry:{amount}}]). Returns [] on any error."""
        try:
            r = await self.http.get(f"{self.s.rest}/addresses/{self.s.agent_addr}/utxos")
            out = []
            for u in (r.json() or [])[:limit]:
                o, e = u.get("outpoint") or {}, u.get("utxoEntry") or {}
                out.append({"txid": o.get("transactionId"), "index": o.get("index", 0),
                            "amount_kas": int(e.get("amount", 0)) / SOMPI})
            return out
        except Exception:
            return []

    async def balance(self):
        try:
            r = await self.http.get(f"{self.s.rest}/addresses/{self.s.agent_addr}/balance")
            return int(r.json().get("balance", 0))
        except Exception:
            return 0

    async def split_utxos(self, values=None, each_kas=None, n=None):
        """Pre-split the agent wallet into EXACT UTXOs (price + fee headroom per signal price, SPLIT_PER_PRICE each,
        default_split_values) or, legacy, n x each_kas. Batched so each tx respects the storage-mass limit (a single
        tx with 20 small outputs is rejected by the SDK: measured offline). Each batch spends the previous change, so we
        wait for it to appear. UNTESTED until funded. Returns txids."""
        from kaspa import Address, PaymentOutput, PrivateKey, kaspa_to_sompi
        if values is None:
            values = [kaspa_to_sompi(each_kas)] * int(n) if each_kas else default_split_values(self.s)
        async with self._lock:
            c = await self._client()
            me, pk, ids = self.s.agent_addr, PrivateKey(self.s.privkey), []
            rate = await self.fee_rate(c)
            remaining = list(values)
            while remaining:
                entries = self._spendable((await c.get_utxos_by_addresses({"addresses": [me]}))["entries"])
                if not entries:
                    raise ChainError("no spendable UTXO for split (waiting for change? retry in a few seconds)")
                big = max(entries, key=entry_amount)
                b = plan_split_batches(entry_amount(big), remaining, rate)[0]
                from kaspa import create_transactions
                res = create_transactions(network_id="testnet-10", entries=[big], change_address=Address(me),
                                          outputs=[PaymentOutput(Address(me), v) for v in b["outputs"]],
                                          priority_fee=0, fee_rate=float(rate))
                if len(res["transactions"]) != 1:
                    raise ChainError("split batch produced != 1 tx")
                t = res["transactions"][0]
                if int(t.fee_amount) > self.s.max_fee_sompi:
                    raise ChainError(f"refused: split fee {int(t.fee_amount)} exceeds MAX_FEE_SOMPI")
                t.sign([pk])
                ids.append(str(await t.submit(c)))
                self._pending[entry_key(big)] = time.monotonic()
                remaining = remaining[len(b["outputs"]):]
                if remaining:
                    await asyncio.sleep(3)             # let the change UTXO appear (TN10 ~1 s blocks)
                    self._pending.pop(entry_key(big), None)
            return ids

    async def close(self):
        await self.http.aclose()
        if self._rpc is not None:
            try:
                await self._rpc.disconnect()
            except Exception:
                pass


def make_chain(settings):
    if settings.mode == "mock":
        return MockChain(settings.agent_addr, fee_floor=settings.fee_floor, fee_headroom=settings.fee_headroom,
                         min_change=settings.min_change_sompi, exact_slack=settings.exact_slack_sompi,
                         max_fee=settings.max_fee_sompi, strict=settings.mock_strict_utxo)
    return KaspaTN10(settings)


if __name__ == "__main__":  # python -m sesamek.chain balance | plan | split
    import sys
    from .config import load_settings
    s = load_settings()
    ch = make_chain(s)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "balance"
    if cmd == "balance":
        print(s.mode, s.agent_addr, asyncio.run(ch.balance()) / SOMPI, "KAS")
    elif cmd == "plan":                       # dry run: the exact UTXO values split would create
        v = default_split_values(s)
        print("fee floor", s.fee_floor, "sompi/gram;", len(v), "UTXOs:", sorted(set(x / SOMPI for x in v)), "KAS")
        bad = infeasible_prices(s)
        if bad:
            print("NOT payable on-chain at this fee floor (storage mass > limit):", [b / SOMPI for b in bad], "KAS")
    elif cmd == "split":
        print(asyncio.run(ch.split_utxos(default_split_values(s))))
