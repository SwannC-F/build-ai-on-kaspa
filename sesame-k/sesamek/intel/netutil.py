"""Shared helpers for the intel modules: one mock-default rule so every module is offline unless KASPA_MODE says otherwise."""
import os
from typing import Optional


def is_mock(mock: Optional[bool] = None) -> bool:
    """Explicit flag wins; otherwise mock unless KASPA_MODE is set to something other than 'mock' (default: mock)."""
    if mock is not None:
        return bool(mock)
    return os.environ.get("KASPA_MODE", "mock").lower() == "mock"
