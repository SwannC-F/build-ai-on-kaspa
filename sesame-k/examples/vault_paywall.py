"""Paid data vault: files sold per download in KAS, each identified by its SHA-256.

    GET /vault           free catalogue: [{sha256, bytes, price_kas}]
    GET /vault/{sha256}  402 -> pay on Kaspa -> the file's bytes

The buyer knows the hash before paying, so after the download it recomputes it and can prove it received
exactly what the catalogue announced (examples/vault_client.py). An unknown hash is a 404 *before* any 402,
so nobody pays for a file that is not there.

Run: uvicorn examples.vault_paywall:app --port 8404   (mock by default; KASPA402_MODE=testnet
KASPA402_PAY_TO=kaspatest:... for Kaspa testnet-10). VAULT_DIR overrides the folder. TESTNET ONLY; not audited."""
import os
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from kaspa402 import Paywall

VAULT_DIR = Path(os.environ.get("VAULT_DIR", Path(__file__).resolve().parent / "vault_files"))
PRICE_KAS = float(os.environ.get("VAULT_PRICE_KAS", 0.2))      # testnet refuses prices below ~0.15 KAS (KIP-9)
_SHA = re.compile(r"^[0-9a-f]{64}$")

app = FastAPI()
pay = Paywall(app)


def _file(sha256: str):
    """The stored file for this hash, or None. Only 64 lowercase hex names: no path tricks."""
    if not _SHA.match(sha256):
        return None
    p = VAULT_DIR / sha256
    return p if p.is_file() else None


@app.middleware("http")
async def unknown_file_is_404_before_402(request: Request, call_next):
    parts = request.url.path.strip("/").split("/")
    if len(parts) == 2 and parts[0] == "vault" and _file(parts[1]) is None:
        return JSONResponse({"error": "not_found"}, status_code=404)
    return await call_next(request)


@app.get("/vault")
async def catalogue():
    files = sorted(p for p in VAULT_DIR.iterdir() if _SHA.match(p.name)) if VAULT_DIR.is_dir() else []
    return [{"sha256": p.name, "bytes": p.stat().st_size, "price_kas": PRICE_KAS} for p in files]


@app.get("/vault/{sha256}")
@pay(price_kas=PRICE_KAS)
async def download(sha256: str):
    return Response(_file(sha256).read_bytes(), media_type="application/octet-stream",
                    headers={"x-content-sha256": sha256})
