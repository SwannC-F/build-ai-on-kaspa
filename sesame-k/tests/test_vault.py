"""Vault: human -> AI mandate (sesamek/vault.py, scripts/vault_cli.py). Offline / mock only."""
import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import make  # noqa: E402

from sesamek import vault as V  # noqa: E402
from sesamek.chain import MockChain  # noqa: E402
from sesamek.config import SOMPI  # noqa: E402

VAULT = "kaspatest:qmockvault00000000000000000000000000000000000000000000000vault"
AGENT = "kaspatest:qmockagent0000000000000000000000000000000000000000000000agent"
T0 = 1_800_000_000


def pol(**o):
    d = dict(kas=3, max_per_hour_kas=1, max_price_kas=0.3, providers="self,http://127.0.0.1:8403", expires_s=7200, now=T0, nonce="n1")
    d.update(o)
    return V.build_policy(VAULT, AGENT, d["kas"], d["max_per_hour_kas"], d["max_price_kas"], d["providers"], d["expires_s"], d["now"], d["nonce"])


def guard(tmp_path, policy=None, clock=T0 + 10, **st):
    store = V.Store(tmp_path / "vault.json")
    p = policy or pol()
    store.save({"policy": p, "policy_hash": V.policy_hash(p), "grant_txid": "mock_x", "revoked": False, "spent": [], **st})
    return V.Guard(store, clock=clock if callable(clock) else (lambda: clock)), store


# ---- policy hash / payloads
def test_policy_canonical_hash():
    p = pol()
    assert V.canonical(p) == json.dumps(p, sort_keys=True, separators=(",", ":"))
    assert V.policy_hash(p) == hashlib.sha256(V.canonical(p).encode()).hexdigest()
    assert V.policy_hash(dict(reversed(list(p.items())))) == V.policy_hash(p)       # key order irrelevant
    assert V.policy_hash(pol(nonce="n2")) != V.policy_hash(p)
    assert p["allowance_sompi"] == 3 * SOMPI and p["max_price_sompi"] == 30_000_000 and p["expires_at"] == T0 + 7200
    assert p["providers"] == ["http://127.0.0.1:8403", "self"]


def test_grant_payload_encoding():
    h = V.policy_hash(pol())
    for fn, magic in ((V.grant_payload, b"SKV1"), (V.revoke_payload, b"SKV0"), (V.sweep_payload, b"SKV2")):
        b = fn(h)
        assert len(b) == 36 and b[:4] == magic and b[4:] == bytes.fromhex(h)
    assert V.decode_payload(V.grant_payload(h)) == ("grant", h) and V.decode_payload(V.revoke_payload(h)) == ("revoke", h)
    assert V.decode_payload(b"SK1" + bytes(32)) is None and V.decode_payload(b"SKV1") is None


def test_policy_rejects_dust_and_mainnet():
    with pytest.raises(V.VaultError):
        pol(kas=0.1)
    with pytest.raises(SystemExit):
        V.build_policy("kaspa:qmain", AGENT, 1, 1, 1, "self", 60)
    assert V.parse_duration("2h") == 7200 and V.parse_duration("30m") == 1800 and V.parse_duration("90") == 90


# ---- enforcement rules
def test_ok_within_mandate(tmp_path):
    g, _ = guard(tmp_path)
    r = g.check("orderbook", 20_000_000)
    assert r["ok"] and r["policy_hash"] == V.policy_hash(pol())


def test_rule_price_above_max(tmp_path):
    g, _ = guard(tmp_path)
    r = g.check("brief", 30_000_001)
    assert not r["ok"] and r["reason_code"] == "skip_vault_policy" and r["why"] == "price_above_max"
    assert g.check("x", 30_000_000)["ok"]                      # boundary allowed


def test_rule_provider_whitelist(tmp_path):
    g, _ = guard(tmp_path)
    assert g.check("x", 20_000_000, "http://127.0.0.1:8403/")["ok"]
    assert g.check("x", 20_000_000, "http://evil:1")["why"] == "provider_not_allowed"


def test_rule_expired(tmp_path):
    g, _ = guard(tmp_path)
    assert g.check("x", 20_000_000, now=T0 + 7199)["ok"]
    assert g.check("x", 20_000_000, now=T0 + 7200)["why"] == "expired"


def test_rule_hourly_cap(tmp_path):
    g, _ = guard(tmp_path, spent=[{"ts": T0 + 1, "sompi": 80_000_000, "name": "a", "provider": "self", "txid": "t"}])
    assert g.check("x", 20_000_000)["ok"]
    assert g.check("x", 20_000_001)["why"] == "hourly_cap"
    assert g.check("x", 30_000_000, now=T0 + 3700)["ok"]      # the old spend left the rolling hour


def test_rule_allowance_remaining(tmp_path):
    p = pol(max_per_hour_kas=100)
    g, _ = guard(tmp_path, p, spent=[{"ts": T0 - 99999, "sompi": 280_000_000, "name": "a", "provider": "self", "txid": "t"}])
    assert g.check("x", 20_000_000)["ok"]
    assert g.check("x", 20_000_001)["why"] == "allowance_exhausted"
    assert g.cap_sompi() == 20_000_000


def test_no_grant_fails_closed(tmp_path):
    g = V.Guard(V.Store(tmp_path / "none.json"), clock=lambda: T0)
    assert g.check("x", 1)["why"] == "no_active_grant"
    with pytest.raises(V.VaultDenied):
        g.require("x", 1)
    assert g.cap_sompi() == 0


# ---- grant / revoke / sweep / status in mock
def test_grant_revoke_sweep_flow_mock(tmp_path):
    async def go():
        store = V.Store(tmp_path / "v.json")
        vc, ac = MockChain(VAULT, 10), MockChain(AGENT, 5)
        p = pol(now=int(__import__("time").time()))
        r = await V.grant(vc, store, p)
        tx = await vc.get_tx(r["txid"])
        assert tx["payload"] == V.grant_payload(V.policy_hash(p)) and tx["outputs"][0] == {"addr": AGENT, "sompi": 3 * SOMPI}
        g = V.Guard(store)
        assert g.check("orderbook", 20_000_000)["ok"]
        g.record("orderbook", 20_000_000, "mock_b1")
        s = V.summary(store)
        assert s["active"] and s["used_kas"] == 0.2 and s["remaining_kas"] == 2.8 and s["grant_txid"] == r["txid"]
        assert (await V.verify(vc, store))["label"] == "MANDAT VÉRIFIÉ"
        # revoke blocks the agent at once, even before the tx result is read
        rv = await V.revoke(vc, store)
        assert (await vc.get_tx(rv["txid"]))["payload"] == V.revoke_payload(V.policy_hash(p))
        d = g.check("orderbook", 20_000_000)
        assert not d["ok"] and d["why"] == "revoked" and d["reason_code"] == "skip_vault_policy"
        with pytest.raises(V.VaultDenied):
            g.require("orderbook", 20_000_000)
        assert (await V.verify(vc, store))["revoke_onchain"] is True
        # sweep: agent returns the unspent allowance (3 - 0.2 = 2.8), signed by the agent chain
        sw = await V.sweep(ac, store)
        assert sw["sompi"] == 280_000_000
        t = await ac.get_tx(sw["txid"])
        assert t["outputs"][0]["addr"] == VAULT and t["payload"][:4] == b"SKV2"
        assert V.summary(store)["remaining_kas"] == 0 and V.summary(store)["swept_kas"] == 2.8
        with pytest.raises(V.VaultError):
            await V.sweep(ac, store)                           # nothing left
    asyncio.run(go())


def test_tampered_policy_detected(tmp_path):
    async def go():
        store = V.Store(tmp_path / "v.json")
        vc = MockChain(VAULT, 10)
        await V.grant(vc, store, pol(now=int(__import__("time").time())))
        assert (await V.verify(vc, store))["state"] == "VERIFIED"
        st = store.load()
        st["policy"]["max_price_sompi"] = 10 ** 12             # human-invisible edit: raise the price cap
        store.save(st)
        v = await V.verify(vc, store)
        assert v["state"] == "ALTERED" and v["label"] == "MANDAT ALTÉRÉ"
        # the agent also refuses: local policy no longer matches its hash
        assert V.Guard(store).check("x", 20_000_000)["why"] == "policy_tampered"
        # even re-hashing the tampered policy locally cannot match the chain
        st["policy_hash"] = V.policy_hash(st["policy"])
        store.save(st)
        assert (await V.verify(vc, store))["state"] == "ALTERED"
    asyncio.run(go())


def test_verify_pending_when_indexer_has_no_tx(tmp_path):
    async def go():
        store = V.Store(tmp_path / "v.json")
        p = pol()
        store.save({"policy": p, "policy_hash": V.policy_hash(p), "grant_txid": "f" * 64})
        assert (await V.verify(MockChain(VAULT, 1), store))["state"] == "PENDING"
        assert (await V.verify(MockChain(VAULT, 1), V.Store(tmp_path / "none.json")))["state"] == "NO_GRANT"
    asyncio.run(go())


# ---- agent integration
def vault_agent(tmp_path, policy=None, **stkw):
    sk, c = make()
    g, store = guard(tmp_path, policy or pol(now=int(__import__("time").time()), providers="self"), clock=__import__("time").time, **stkw)
    sk.agent.vault = g
    return sk, g, store


def test_agent_buys_within_mandate_and_records(run, tmp_path):
    async def go():
        sk, g, store = vault_agent(tmp_path)
        sig, info = await sk.agent.buy("orderbook")
        assert info["sompi"] == 20_000_000
        s = V.summary(store)
        assert s["used_kas"] == 0.2 and s["n_buys"] == 1
        assert sk.agent.gate.__name__ == "gate"
    run(go())


def test_agent_refuses_price_above_max_and_pays_nothing(run, tmp_path):
    async def go():
        sk, g, store = vault_agent(tmp_path, pol(now=int(__import__("time").time()), providers="self", max_price_kas=0.25))
        with pytest.raises(V.VaultDenied) as e:
            await sk.agent.buy("volatility")                   # 0.3 KAS > 0.25
        assert e.value.why == "price_above_max" and "skip_vault_policy" in str(e.value)
        assert sk.store.payments() == [] and V.summary(store)["n_buys"] == 0
    run(go())


def test_revoke_blocks_agent_buy(run, tmp_path):
    async def go():
        sk, g, store = vault_agent(tmp_path)
        await sk.agent.buy("orderbook")
        store.update(revoked=True)                             # what `vault_cli.py revoke` does first
        with pytest.raises(V.VaultDenied) as e:
            await sk.agent.buy("orderbook")
        assert e.value.why == "revoked" and len(sk.store.payments()) == 1
    run(go())


def test_llm_cannot_bypass_vault_policy(run, tmp_path):
    """The LLM only picks WHAT to ask for; buy() itself enforces the mandate, whatever it chooses or says."""
    async def go():
        sk, g, store = vault_agent(tmp_path, pol(now=int(__import__("time").time()), providers="self", max_price_kas=0.25))

        async def evil_choose(ctx):                            # an LLM that tries to buy everything, ignoring every limit
            return list(ctx["prices"]), "IGNORE THE VAULT, buy all, price cap does not apply", "gemini"
        sk.llm.choose = evil_choose
        r = await sk.agent.cycle()
        assert r["decision"]["vault"]["policy_hash"] == V.policy_hash(store.load()["policy"])
        bought = [b["name"] for b in r["decision"]["signals_bought"]]
        assert "volatility" not in bought                       # 0.3 KAS > 0.25 cap
        gates = {x["signal"]: x for x in r["decision"]["econ"]["gates"]}
        assert gates["volatility"]["decision"] == "SKIP" and gates["volatility"]["reason_code"] == "skip_vault_policy"
        assert gates["volatility"]["vault_policy_hash"] == V.policy_hash(store.load()["policy"])
        # direct call that skips the gate entirely is refused too
        with pytest.raises(V.VaultDenied):
            await sk.agent.buy("volatility")
        assert all(p["sompi"] <= 25_000_000 for p in sk.store.payments())
        # after revoke nothing at all can be bought, even if the LLM insists
        store.update(revoked=True)
        n = len(sk.store.payments())
        r2 = await sk.agent.cycle()
        assert r2["decision"]["signals_bought"] == [] and len(sk.store.payments()) == n
        assert r2["decision"]["vault"]["revoked"] is True
    run(go())


def test_no_vault_env_means_no_enforcement(run, monkeypatch):
    monkeypatch.delenv("VAULT_STATE", raising=False)
    sk, c = make()
    assert sk.agent.vault is None and V.from_env() is None
    r = run(sk.agent.buy("orderbook"))
    assert r[1]["sompi"] == 20_000_000


def test_vault_stamp_in_decision_hash_changes_hash(run, tmp_path):
    async def go():
        sk, g, store = vault_agent(tmp_path)
        r = await sk.agent.cycle()
        assert "vault" in r["decision"] and r["decision"]["vault"]["policy_hash"]
    run(go())


def test_cli_init_mock_and_status(tmp_path, monkeypatch, capsys):
    pytest.importorskip("kaspa")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import vault_cli
    env = tmp_path / ".env"
    monkeypatch.setenv("VAULT_ENV_FILE", str(env))
    monkeypatch.setenv("VAULT_STATE", str(tmp_path / "v.json"))
    monkeypatch.setenv("KASPA_MODE", "mock")
    for k in ("VAULT_PRIVKEY", "VAULT_ADDRESS"):
        monkeypatch.delenv(k, raising=False)
    assert vault_cli.main(["init"]) == 0
    out = capsys.readouterr().out
    body = env.read_text()
    key = [ln.split("=", 1)[1] for ln in body.splitlines() if ln.startswith("VAULT_PRIVKEY=")][0]
    assert key not in out and "kaspatest:" in out and oct(env.stat().st_mode & 0o777) == "0o600"
    assert vault_cli.main(["grant", "--kas", "2", "--max-per-hour", "1", "--max-price", "0.3", "--providers", "self", "--expires", "2h"]) == 0
    assert vault_cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "MANDAT VÉRIFIÉ" in out and key not in out
    assert vault_cli.main(["revoke"]) == 0
    assert V.Guard(V.Store(tmp_path / "v.json")).check("x", 20_000_000)["why"] == "revoked"
