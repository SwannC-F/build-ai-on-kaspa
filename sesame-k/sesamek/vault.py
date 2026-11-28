"""Vault: human -> AI -> Kaspa mandate on TN10 L1 only, no smart contract.

  HUMAN vault (key the AI never sees)  --grant tx, payload "SKV1"+sha256(policy)-->  AGENT address
  agent enforces the policy before EVERY paid buy (Guard.check), each decision records the policy hash
  HUMAN revoke tx, payload "SKV0"+policy hash = kill switch ; sweep = agent returns the unspent allowance (payload "SKV2"+hash)

Trust model (honest): the policy is enforced by the agent SOFTWARE; it is published (hash on chain) and every decision
is anchored with the hash it ran under, so a deviation is provable. On-chain enforcement needs covenants (KIP-16/17/20,
roadmap, conditional on the network upgrade). Pure functions + a small json state file; the chain is injected."""
import hashlib
import json
import os
import time
from pathlib import Path

from .config import SOMPI, guard_address

MAGIC_GRANT, MAGIC_REVOKE, MAGIC_SWEEP = b"SKV1", b"SKV0", b"SKV2"
MIN_OUTPUT_SOMPI = 20_000_000          # KIP-9 safe: every vault output >= 0.2 KAS
REVOKE_SOMPI = 100_000_000             # revoke tx pays 1 KAS back to the vault: a 0.2 KAS output from a ~3 KAS UTXO has storage-mass fee > MAX_FEE_SOMPI (measured on TN10)
EXPLORER = "https://explorer-tn10.kaspa.org/txs/"
REASON = "skip_vault_policy"
STATE_ENV = "VAULT_STATE"
DEFAULT_STATE = Path(__file__).resolve().parent.parent / "data" / "vault.json"


class VaultError(Exception):
    pass


class VaultDenied(RuntimeError):
    """Raised inside the agent's buy path: the vault policy forbids this payment."""

    def __init__(self, why, message, policy_hash=None):
        super().__init__(f"{REASON}: {message}")
        self.why, self.message, self.policy_hash = why, message, policy_hash


# ---------------------------------------------------------------- policy / payloads
def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def policy_hash(policy: dict) -> str:
    return hashlib.sha256(canonical(policy).encode()).hexdigest()


def grant_payload(phash: str) -> bytes:
    return MAGIC_GRANT + bytes.fromhex(phash)           # 4 + 32 = 36 bytes


def revoke_payload(phash: str) -> bytes:
    return MAGIC_REVOKE + bytes.fromhex(phash)


def sweep_payload(phash: str) -> bytes:
    return MAGIC_SWEEP + bytes.fromhex(phash)


def decode_payload(b: bytes):
    """-> (kind 'grant'|'revoke'|'sweep', hash hex) or None."""
    kinds = {MAGIC_GRANT: "grant", MAGIC_REVOKE: "revoke", MAGIC_SWEEP: "sweep"}
    if len(b) == 36 and b[:4] in kinds:
        return kinds[b[:4]], b[4:].hex()
    return None


def parse_duration(s) -> int:
    """'2h', '30m', '90s', '1d' or plain seconds -> seconds."""
    s = str(s).strip().lower()
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    n = int(float(s[:-1]) * mult[s[-1]]) if s and s[-1] in mult else int(float(s))
    if n <= 0:
        raise VaultError("duration must be positive")
    return n


def kas_to_sompi(x) -> int:
    return int(round(float(x) * SOMPI))


def build_policy(vault_addr, agent_addr, kas, max_per_hour_kas, max_price_kas, providers, expires_s, now=None, nonce=None):
    guard_address(vault_addr)
    guard_address(agent_addr)
    allowance = kas_to_sompi(kas)
    if allowance < MIN_OUTPUT_SOMPI:
        raise VaultError("allowance must be >= 0.2 KAS (KIP-9 storage mass)")
    now = int(time.time() if now is None else now)
    provs = [p.strip().rstrip("/") for p in (providers.split(",") if isinstance(providers, str) else providers) if p.strip()]
    if not provs:
        raise VaultError("at least one provider (self or an http(s) base URL)")
    return {"v": 1, "vault": vault_addr, "agent": agent_addr, "allowance_sompi": allowance,
            "max_per_hour_sompi": kas_to_sompi(max_per_hour_kas), "max_price_sompi": kas_to_sompi(max_price_kas),
            "providers": sorted(set(provs)), "issued_at": now, "expires_at": now + int(expires_s),
            "nonce": nonce or hashlib.sha256(os.urandom(16)).hexdigest()[:16]}


# ---------------------------------------------------------------- state file
class Store:
    """data/vault.json: policy, hash, grant/revoke/sweep txids, spend log. Re-read on every call (CLI revoke is seen at once)."""

    def __init__(self, path=None):
        self.path = Path(path or os.environ.get(STATE_ENV) or DEFAULT_STATE)

    def load(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def save(self, st: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1, sort_keys=True))
        tmp.replace(self.path)

    def update(self, **kw):
        st = self.load()
        st.update(kw)
        self.save(st)
        return st


def explorer(txid):
    return None if not txid or txid.startswith("mock_") else EXPLORER + txid


# ---------------------------------------------------------------- enforcement
class Guard:
    """Enforced by the agent before every paid buy. Fail-closed: no grant, tampered or unreadable state = deny."""

    def __init__(self, store: Store, clock=time.time):
        self.store, self.clock = store, clock

    def _view(self):
        st = self.store.load()
        pol = st.get("policy")
        if not pol:
            return st, None, None
        return st, pol, st.get("policy_hash")

    def policy_hash(self):
        return self._view()[2]

    def used_sompi(self, st=None):
        return sum(int(x["sompi"]) for x in (st or self.store.load()).get("spent", []))

    def hour_sompi(self, now, st=None):
        return sum(int(x["sompi"]) for x in (st or self.store.load()).get("spent", []) if now - x["ts"] < 3600)

    def check(self, name, sompi, provider="self", now=None):
        """-> {"ok","why","message","policy_hash"}; why is a machine code, the global reason is skip_vault_policy."""
        now = self.clock() if now is None else now
        st, pol, ph = self._view()

        def no(why, msg):
            return {"ok": False, "reason_code": REASON, "why": why, "message": f"SKIP : mandat vault ({why}) : {msg}",
                    "policy_hash": ph}
        if not pol:
            return no("no_active_grant", "aucun mandat accordé par l'humain")
        if policy_hash(pol) != ph:
            return no("policy_tampered", "la politique locale ne correspond plus à son empreinte")
        if st.get("revoked"):
            return no("revoked", "mandat révoqué par l'humain (kill switch)")
        if now >= pol["expires_at"]:
            return no("expired", "mandat expiré")
        prov = (provider or "self").rstrip("/")
        if prov not in pol["providers"]:
            return no("provider_not_allowed", f"fournisseur {prov} hors liste blanche")
        sompi = int(sompi)
        if sompi > pol["max_price_sompi"]:
            return no("price_above_max", f"prix {sompi / SOMPI:.4f} KAS > max {pol['max_price_sompi'] / SOMPI:.4f} KAS")
        if self.hour_sompi(now, st) + sompi > pol["max_per_hour_sompi"]:
            return no("hourly_cap", f"plafond horaire {pol['max_per_hour_sompi'] / SOMPI:.4f} KAS atteint")
        if self.used_sompi(st) + sompi > pol["allowance_sompi"]:
            return no("allowance_exhausted", f"enveloppe {pol['allowance_sompi'] / SOMPI:.4f} KAS épuisée")
        return {"ok": True, "reason_code": "vault_ok", "why": "ok", "message": "mandat vault respecté", "policy_hash": ph}

    def require(self, name, sompi, provider="self", now=None):
        r = self.check(name, sompi, provider, now)
        if not r["ok"]:
            raise VaultDenied(r["why"], r["message"], r["policy_hash"])
        return r

    def cap_sompi(self, provider="self", now=None):
        """Largest single payment the mandate allows right now (0 = nothing). For clients that learn the price late."""
        now = self.clock() if now is None else now
        st, pol, ph = self._view()
        if not pol or policy_hash(pol) != ph or st.get("revoked") or now >= pol["expires_at"] \
                or (provider or "self").rstrip("/") not in pol["providers"]:
            return 0
        return max(0, min(pol["max_price_sompi"], pol["max_per_hour_sompi"] - self.hour_sompi(now, st),
                          pol["allowance_sompi"] - self.used_sompi(st)))

    def record(self, name, sompi, txid, provider="self", now=None):
        st = self.store.load()
        st.setdefault("spent", []).append({"ts": self.clock() if now is None else now, "sompi": int(sompi), "name": name,
                                           "provider": provider, "txid": txid})
        self.store.save(st)

    def stamp(self):
        """Block added to every hashed decision: the policy it ran under."""
        st, pol, ph = self._view()
        return {"policy_hash": ph, "revoked": bool(st.get("revoked")), "used_sompi": self.used_sompi(st)}


def from_env():
    """Agent hook: a Guard only when VAULT_STATE is set (opt-in, existing behaviour unchanged otherwise)."""
    p = os.environ.get(STATE_ENV)
    return Guard(Store(p)) if p else None


# ---------------------------------------------------------------- actions (chain injected, mock or testnet)
async def grant(vault_chain, store: Store, policy: dict):
    """Human -> AI. One tx vault -> agent for the allowance, payload SKV1+sha256(policy). Stores policy + txid."""
    ph = policy_hash(policy)
    txid = await vault_chain.pay(policy["agent"], policy["allowance_sompi"], grant_payload(ph))
    st = store.load()
    st.update(policy=policy, policy_hash=ph, grant_txid=txid, grant_ts=int(time.time()), revoked=False, revoke_txid=None,
              spent=[], sweeps=[])
    _remember(st, vault_chain, txid, grant_payload(ph))
    store.save(st)
    return {"txid": txid, "policy_hash": ph, "url": explorer(txid)}


async def revoke(vault_chain, store: Store):
    """Kill switch. Local flag first (the agent refuses at once), then the SKV0 tx (proof). Returns even if the tx fails."""
    st = store.load()
    if not st.get("policy"):
        raise VaultError("no grant to revoke")
    ph = st["policy_hash"]
    st.update(revoked=True, revoke_ts=int(time.time()))
    store.save(st)
    txid = await vault_chain.pay(st["policy"]["vault"], REVOKE_SOMPI, revoke_payload(ph))
    st = store.load()
    st["revoke_txid"] = txid
    _remember(st, vault_chain, txid, revoke_payload(ph))
    store.save(st)
    return {"txid": txid, "policy_hash": ph, "url": explorer(txid)}


async def sweep(agent_chain, store: Store, amount_sompi=None, all_balance=False):
    """Human-triggered return: the agent sends its unspent allowance (or all its balance) back to the vault, signed by the
    agent key. Default amount = allowance granted - spent - already swept."""
    st = store.load()
    pol = st.get("policy")
    if not pol:
        raise VaultError("no grant")
    ph = st["policy_hash"]
    used = sum(int(x["sompi"]) for x in st.get("spent", []))
    swept = sum(int(x["sompi"]) for x in st.get("sweeps", []))
    left = pol["allowance_sompi"] - used - swept
    bal = await agent_chain.balance()
    reserve = 2_000_000                                   # fee headroom
    if all_balance:
        amount = bal - reserve
    elif amount_sompi is not None:
        amount = int(amount_sompi)
    else:
        amount = left
    amount = min(amount, bal - reserve)
    if amount < MIN_OUTPUT_SOMPI:
        raise VaultError(f"nothing to sweep (amount {amount / SOMPI:.4f} KAS < 0.2 KAS)")
    txid = await agent_chain.pay(pol["vault"], amount, sweep_payload(ph))
    st = store.load()
    st.setdefault("sweeps", []).append({"ts": int(time.time()), "sompi": amount, "txid": txid})
    _remember(st, agent_chain, txid, sweep_payload(ph))
    store.save(st)
    return {"txid": txid, "sompi": amount, "url": explorer(txid)}


def _remember(st, chain, txid, payload):
    if getattr(chain, "mode", "") == "mock":              # mock txs live in memory only: keep payloads for status across runs
        st.setdefault("mock_txs", {})[txid] = payload.hex()


async def _payload_of(chain, st, txid):
    if txid and txid in st.get("mock_txs", {}):
        return bytes.fromhex(st["mock_txs"][txid]), True
    tx = await chain.get_tx(txid) if txid else None
    if not tx or not tx.get("payload"):
        return None, False
    return tx["payload"], bool(tx.get("accepted"))


async def verify(chain, store: Store):
    """On-chain check: the grant tx payload must equal SKV1+sha256(canonical LOCAL policy).
    -> {"state": VERIFIED|ALTERED|PENDING|NO_GRANT, "label", ...}. Same for the revoke tx."""
    st = store.load()
    pol = st.get("policy")
    if not pol:
        return {"state": "NO_GRANT", "label": "AUCUN MANDAT"}
    local = policy_hash(pol)
    out = {"local_hash": local, "stored_hash": st.get("policy_hash"), "grant_txid": st.get("grant_txid")}
    pl, acc = await _payload_of(chain, st, st.get("grant_txid"))
    if pl is None:
        return {**out, "state": "PENDING", "label": "EN ATTENTE d'indexation"}
    dec = decode_payload(pl)
    out["onchain_hash"] = dec[1] if dec else None
    ok = bool(dec) and dec[0] == "grant" and dec[1] == local and local == st.get("policy_hash")
    out.update(state="VERIFIED" if ok else "ALTERED", label="MANDAT VÉRIFIÉ" if ok else "MANDAT ALTÉRÉ", accepted=acc)
    if st.get("revoke_txid"):
        rp, _ = await _payload_of(chain, st, st["revoke_txid"])
        rd = decode_payload(rp) if rp else None
        out["revoke_onchain"] = bool(rd and rd[0] == "revoke" and rd[1] == local)
    return out


def summary(store: Store, now=None):
    """Read-only view for status / the site: policy, used vs granted, txids with explorer links."""
    st = store.load()
    pol = st.get("policy")
    if not pol:
        return {"active": False}
    now = time.time() if now is None else now
    used = sum(int(x["sompi"]) for x in st.get("spent", []))
    swept = sum(int(x["sompi"]) for x in st.get("sweeps", []))
    return {"active": not st.get("revoked") and now < pol["expires_at"], "revoked": bool(st.get("revoked")),
            "expired": now >= pol["expires_at"], "policy": pol, "policy_hash": st.get("policy_hash"),
            "granted_kas": pol["allowance_sompi"] / SOMPI, "used_kas": used / SOMPI, "swept_kas": swept / SOMPI,
            "remaining_kas": (pol["allowance_sompi"] - used - swept) / SOMPI,
            "grant_txid": st.get("grant_txid"), "grant_url": explorer(st.get("grant_txid")),
            "revoke_txid": st.get("revoke_txid"), "revoke_url": explorer(st.get("revoke_txid")),
            "sweeps": [{**x, "url": explorer(x["txid"])} for x in st.get("sweeps", [])], "n_buys": len(st.get("spent", []))}


def chain_as(settings, privkey, addr, mock_balance_kas=100.0):
    """A chain adapter signing as another key (the vault). Mock settings -> MockChain, testnet -> KaspaTN10."""
    import dataclasses
    from .chain import KaspaTN10, MockChain
    guard_address(addr)
    if settings.mode == "mock":
        return MockChain(addr, balance_kas=mock_balance_kas, fee_floor=settings.fee_floor, max_fee=settings.max_fee_sompi,
                         min_change=settings.min_change_sompi, exact_slack=settings.exact_slack_sompi)
    return KaspaTN10(dataclasses.replace(settings, privkey=privkey, agent_addr=addr))
