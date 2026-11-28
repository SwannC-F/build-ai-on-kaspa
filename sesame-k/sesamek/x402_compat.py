"""Alias: the implementation moved to kaspa402.x402_compat (same module object, so tests/monkeypatches keep working)."""
import sys

from kaspa402 import x402_compat as _impl

sys.modules[__name__] = _impl
