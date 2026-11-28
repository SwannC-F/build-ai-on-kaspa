"""DEMO_TRUST_LOOPBACK=1: the demo laptop's own browser may spend without pasting the admin token,
but only same-machine, non-proxied, loopback-Host, same-origin requests (anti DNS-rebinding)."""
import httpx
from conftest import make


def _mode(app_client, base, headers=None):
    import asyncio
    sk, _ = app_client
    from sesamek.app import create_app  # noqa: F401  (app already built by make)
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=_app(sk)), base_url=base)
    return asyncio.run(c.get("/api/mode", headers=headers or {})).json()["admin_token_required"]


def _app(sk):
    # make() returns (sk, client); rebuild a client on the same app through the client's transport
    return _APPS[id(sk)]


_APPS = {}


def _make(**over):
    sk, client = make(**over)
    _APPS[id(sk)] = client._transport.app
    return sk, client


def test_flag_off_requires_token_even_on_loopback():
    p = _make(ADMIN_TOKEN="s3")
    assert _mode(p, "http://127.0.0.1:8402") is True


def test_flag_on_same_machine_browser_needs_no_token():
    p = _make(ADMIN_TOKEN="s3", DEMO_TRUST_LOOPBACK="1")
    assert _mode(p, "http://127.0.0.1:8402") is False
    assert _mode(p, "http://localhost:8402") is False
    assert _mode(p, "http://localhost:8402", {"origin": "http://localhost:8402"}) is False


def test_flag_on_blocks_dns_rebinding_cross_origin_and_proxies():
    p = _make(ADMIN_TOKEN="s3", DEMO_TRUST_LOOPBACK="1")
    assert _mode(p, "http://evil.example") is True                                    # Host not loopback
    assert _mode(p, "http://127.0.0.1:8402", {"origin": "http://evil.example"}) is True  # cross-site page
    assert _mode(p, "http://127.0.0.1:8402", {"x-forwarded-for": "1.2.3.4"}) is True     # proxied


def test_flag_on_still_accepts_the_token():
    import asyncio
    sk, _ = p = _make(ADMIN_TOKEN="s3", DEMO_TRUST_LOOPBACK="1")
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=_app(sk)), base_url="http://evil.example")
    r = asyncio.run(c.get("/api/mode", headers={"x-admin-token": "s3"}))
    assert r.status_code == 200
