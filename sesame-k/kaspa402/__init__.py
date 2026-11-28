"""kaspa402: HTTP 402 paywalls paid in KAS on Kaspa testnet-10, in ~10 lines. TESTNET ONLY, not audited.
Aligned with the community kaspa-x402 binding (field names, headers), not certified against it."""
from .client import Kaspa402Client, PaymentError, decode_settlement
from .kip9 import Kip9Error
from .server import Paywall

__all__ = ["Paywall", "Kaspa402Client", "PaymentError", "Kip9Error", "decode_settlement"]
__version__ = "0.1.0"
