"""Canonical decision JSON, sha256, merkle root + proofs (anchor = 32-byte root only)."""
import hashlib
import json

MAGIC = b"SK1"


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha(b: bytes) -> bytes:
    return hashlib.sha256(b).digest()


def decision_hash(decision: dict) -> str:
    return sha(canonical(decision).encode()).hex()


def merkle_root(leaves_hex: list[str]) -> str:
    if not leaves_hex:
        raise ValueError("no leaves")
    level = [bytes.fromhex(h) for h in leaves_hex]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [sha(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return level[0].hex()


def merkle_proof(leaves_hex: list[str], index: int) -> list[tuple[str, str]]:
    level = [bytes.fromhex(h) for h in leaves_hex]
    proof = []
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        sib = index ^ 1
        proof.append((level[sib].hex(), "L" if sib < index else "R"))
        level = [sha(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
        index //= 2
    return proof


def verify_proof(leaf_hex: str, proof: list, root_hex: str) -> bool:
    cur = bytes.fromhex(leaf_hex)
    for sib, side in proof:
        s = bytes.fromhex(sib)
        cur = sha(s + cur) if side == "L" else sha(cur + s)
    return cur.hex() == root_hex


def anchor_payload(root_hex: str) -> bytes:
    return MAGIC + bytes.fromhex(root_hex)
