#!/usr/bin/env python
"""Vault CLI: human -> AI mandate on Kaspa TN10 (no smart contract). See docs/VAULT.md.

  vault_cli.py init                          new vault key -> .env (chmod 600), prints only the address
  vault_cli.py fund --kas 5                  agent wallet -> vault (testnet convenience, agent key signs)
  vault_cli.py grant --kas 3 --max-per-hour 1 --max-price 0.3 --providers self,http://127.0.0.1:8403 --expires 2h
  vault_cli.py revoke                        kill switch (SKV0 tx), the agent refuses to pay from now on
  vault_cli.py sweep [--kas X | --all]       agent returns its unspent allowance to the vault (agent key signs)
  vault_cli.py status                        balance, used/granted, policy, txids, on-chain check (MANDAT VÉRIFIÉ)

Mode follows KASPA_MODE (mock default in tests; testnet = real TN10). State: data/vault.json (or $VAULT_STATE).
Keys are read from .env by the library and never printed. TESTNET-10 only. Run from the sesame-k directory."""
import argparse
import asyncio
import json
import os
import secrets
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sesamek import vault as V  # noqa: E402
from sesamek.chain import make_chain  # noqa: E402
from sesamek.config import ROOT, SOMPI, load_settings, read_env_file  # noqa: E402


def env_path():
    return Path(os.environ.get("VAULT_ENV_FILE") or ROOT / ".env")


def vault_identity():
    e = {**read_env_file(env_path()), **os.environ}
    k, a = e.get("VAULT_PRIVKEY", ""), e.get("VAULT_ADDRESS", "")
    if not k or not a:
        raise V.VaultError("no vault key: run `vault_cli.py init` first")
    return k, a


def vault_chain(s):
    k, a = vault_identity()
    return V.chain_as(s, k, a)


def cmd_init(a, s):
    p = env_path()
    if "VAULT_PRIVKEY" in read_env_file(p) and not a.force:
        _, addr = vault_identity()
        print(f"vault already initialised: {addr}  (use --force to replace; the old key is lost)")
        return 0
    from kaspa import PrivateKey
    key = secrets.token_hex(32)
    addr = PrivateKey(key).to_public_key().to_address("testnet").to_string()
    V.guard_address(addr)
    lines = [ln for ln in (p.read_text().splitlines() if p.exists() else [])
             if not ln.strip().startswith(("VAULT_PRIVKEY", "VAULT_ADDRESS"))]
    lines += [f"VAULT_PRIVKEY={key}", f"VAULT_ADDRESS={addr}"]
    p.write_text("\n".join(lines) + "\n")
    os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    print(f"vault address: {addr}\n(key stored in {p.name}, chmod 600, never printed; the AI agent never loads it)")
    return 0


async def cmd_fund(a, s):
    _, vaddr = vault_identity()
    chain = make_chain(s)
    txid = await chain.pay(vaddr, V.kas_to_sompi(a.kas), b"SKV-fund")
    print(f"funded vault with {a.kas} KAS  txid {txid}  {V.explorer(txid) or ''}")
    await chain.close()


async def cmd_grant(a, s):
    k, vaddr = vault_identity()
    pol = V.build_policy(vaddr, s.agent_addr, a.kas, a.max_per_hour, a.max_price, a.providers, V.parse_duration(a.expires))
    vc = V.chain_as(s, k, vaddr)
    r = await V.grant(vc, V.Store(), pol)
    print(f"GRANT {a.kas} KAS -> agent  policy sha256 {r['policy_hash']}\n  payload SKV1+hash (36 bytes)\n  txid {r['txid']}  {r['url'] or ''}")
    await vc.close()


async def cmd_revoke(a, s):
    vc = vault_chain(s)
    r = await V.revoke(vc, V.Store())
    print(f"REVOKED (kill switch). The agent refuses to pay.\n  payload SKV0+hash  txid {r['txid']}  {r['url'] or ''}")
    await vc.close()


async def cmd_sweep(a, s):
    chain = make_chain(s)
    r = await V.sweep(chain, V.Store(), V.kas_to_sompi(a.kas) if a.kas else None, a.all)
    print(f"SWEEP {r['sompi'] / SOMPI:.4f} KAS agent -> vault (signed by the agent key)  txid {r['txid']}  {r['url'] or ''}")
    await chain.close()


async def cmd_status(a, s):
    store = V.Store()
    vc = vault_chain(s)
    sm = V.summary(store)
    print(f"vault balance : {await vc.balance() / SOMPI:.4f} KAS   ({s.mode})")
    if not sm["active"] and not sm.get("policy"):
        print("no grant yet")
        await vc.close()
        return
    p = sm["policy"]
    state = "REVOKED" if sm["revoked"] else "EXPIRED" if sm["expired"] else "ACTIVE"
    print(f"mandate       : {state}  hash {sm['policy_hash']}")
    print(f"allowance     : used {sm['used_kas']:.4f} / granted {sm['granted_kas']:.4f} KAS  (swept back {sm['swept_kas']:.4f}, {sm['n_buys']} buys)")
    print(f"policy        : max/hour {p['max_per_hour_sompi'] / SOMPI} KAS, max price {p['max_price_sompi'] / SOMPI} KAS, "
          f"providers {','.join(p['providers'])}, expires_at {p['expires_at']}")
    print(f"grant tx      : {sm['grant_txid']}  {sm['grant_url'] or ''}")
    if sm["revoke_txid"]:
        print(f"revoke tx     : {sm['revoke_txid']}  {sm['revoke_url'] or ''}")
    for w in sm["sweeps"]:
        print(f"sweep tx      : {w['txid']}  {w['url'] or ''}  ({w['sompi'] / SOMPI:.4f} KAS)")
    v = await V.verify(vc, store)
    print(f"on-chain      : {v['label']}" + (f"  (local {v['local_hash'][:16]}.. vs chain {str(v.get('onchain_hash'))[:16]}..)" if v["state"] == "ALTERED" else ""))
    if "revoke_onchain" in v:
        print(f"revoke on-chain: {'OK' if v['revoke_onchain'] else 'MISMATCH'}")
    if a.json:
        print(json.dumps({**sm, "verify": v}, default=str))
    await vc.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--force", action="store_true")
    f = sub.add_parser("fund")
    f.add_argument("--kas", type=float, required=True)
    g = sub.add_parser("grant")
    g.add_argument("--kas", type=float, required=True)
    g.add_argument("--max-per-hour", type=float, required=True)
    g.add_argument("--max-price", type=float, required=True)
    g.add_argument("--providers", default="self")
    g.add_argument("--expires", default="2h")
    sub.add_parser("revoke")
    w = sub.add_parser("sweep")
    w.add_argument("--kas", type=float)
    w.add_argument("--all", action="store_true")
    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    s = load_settings()
    try:
        fn = globals()["cmd_" + a.cmd]
        r = fn(a, s)
        return asyncio.run(r) or 0 if asyncio.iscoroutine(r) else r
    except V.VaultError as e:
        print("vault error:", e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
