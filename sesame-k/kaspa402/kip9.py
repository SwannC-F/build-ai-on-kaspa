"""KIP-9 guard: refuse prices that Kaspa L1 cannot carry (storage mass), before a client ever sees a 402 it cannot pay.

KIP-9 storage mass = C * (sum 1/output - sum 1/input), C = 1e12 sompi; the standard limit is 100_000.
A small payment WITH change is rejected by nodes: measured on TN10, 0.01 and 0.05 KAS cannot be paid, 0.2 KAS and up can
(research/TESTNET_FINDINGS.md). So the default floor is 0.15 KAS (practical, includes change-making wallets); the
theoretical exact-UTXO minimum (input = price + fee, no change) is lower, see `min_exact_price_sompi`.
Uses the kaspa SDK `calculate_storage_mass` when installed, else the verified closed-form formula (+-2)."""
from __future__ import annotations

SOMPI = 100_000_000
KIP9_C = 10 ** 12
MAX_STANDARD_MASS = 100_000
MIN_PRICE_KAS_TN10 = 0.15           # practical floor measured on TN10 (matches sesamek.config.MIN_TESTNET_PRICE_KAS)
MIN_PRICE_SOMPI = int(round(MIN_PRICE_KAS_TN10 * SOMPI))


class Kip9Error(ValueError):
    """The price or transaction shape cannot be paid on Kaspa L1 (storage mass above the standard limit)."""


def _formula(inputs, outputs) -> int:
    o = sum(KIP9_C / v for v in outputs if v > 0)
    i = sum(KIP9_C / v for v in inputs if v > 0)
    return max(0, int(round(o - i)))


def sdk_available() -> bool:
    try:
        import kaspa  # noqa: F401
        return hasattr(kaspa, "calculate_storage_mass")
    except Exception:
        return False


def storage_mass(inputs, outputs, network: str = "testnet-10") -> int:
    """Storage mass of a tx with these input/output values (sompi). SDK when available, else the formula."""
    if sdk_available():
        import kaspa
        try:
            m = kaspa.calculate_storage_mass(network, list(inputs), list(outputs))
            if m is not None:
                return int(m)
        except Exception:
            pass
    return _formula(inputs, outputs)


def check_mass(inputs, outputs, network: str = "testnet-10") -> int:
    """Raise Kip9Error if the tx would exceed the standard mass limit; else return its storage mass."""
    m = storage_mass(inputs, outputs, network)
    if m > MAX_STANDARD_MASS:
        raise Kip9Error(f"KIP-9 storage mass {m} > {MAX_STANDARD_MASS}: this payment shape is non-standard")
    return m


def min_exact_price_sompi(payload_len: int = 36, rate: float = 100.0, headroom: float = 1.2) -> int:
    """Smallest price payable as a 1-in/1-out tx with NO change (input = price + fee*headroom). Lower bound only."""
    from sesamek.chain import min_exact_price      # pure helper, no network
    return min_exact_price(payload_len, rate, headroom)


def min_price_sompi(*, practical: bool = True, payload_len: int = 36, rate: float = 100.0) -> int:
    """Price floor. practical=True (default): 0.15 KAS measured on TN10. False: the theoretical exact-UTXO minimum."""
    return MIN_PRICE_SOMPI if practical else min_exact_price_sompi(payload_len, rate)


def check_price(price_kas: float, *, enforce: bool = True, practical: bool = True) -> int:
    """Validate a per-call price in KAS; returns sompi. enforce=False only warns by returning (caller may log)."""
    sompi = int(round(float(price_kas) * SOMPI))
    if sompi <= 0:
        raise Kip9Error("price must be positive")
    floor = min_price_sompi(practical=practical)
    if enforce and sompi < floor:
        raise Kip9Error(f"REFUSED: price {price_kas} KAS is below the KIP-9 floor {floor / SOMPI:g} KAS. "
                        "Kaspa L1 rejects such a payment (storage mass); sub-cent prices need covenants/batching.")
    return sompi
