"""Settings. Reads .env (never printed) then os.environ. TESTNET-10 only."""
import os
from urllib.parse import urlparse
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOMPI = 100_000_000
MIN_TESTNET_PRICE_KAS = 0.15   # KIP-9 storage mass floor (research/TESTNET_FINDINGS.md)
DYN_FRESH_S = 600              # PRICE_MODE=dynamic: a headline younger than this makes the brief worth more
DYN_FRESH_MULT = 1.2           # ... +20%


def parse_env_value(raw: str) -> str:
    """Value part of a KEY=VALUE .env line. Strips surrounding whitespace and an inline comment
    ("VALUE   # comment": a '#' preceded by whitespace). A '#' glued to the value stays (tokens may contain it).
    A quoted value ("..." or '...') is taken up to its closing quote, so a '#' inside quotes is kept."""
    v = raw.strip()
    if v[:1] in ("'", '"'):
        end = v.find(v[0], 1)
        if end > 0:
            return v[1:end]
    m = re.search(r"\s#", v)
    if m:
        v = v[:m.start()]
    elif v.startswith("#"):
        v = ""
    return v.strip()


def read_env_file(path=None):
    d = {}
    p = Path(path) if path else ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].lstrip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                d[k.strip()] = parse_env_value(v)
    return d


class NetworkGuardError(SystemExit):
    pass


def guard_address(addr: str) -> str:
    if not isinstance(addr, str) or not addr.startswith("kaspatest:"):
        raise NetworkGuardError("REFUSED: only kaspatest: addresses are allowed (TESTNET-10 only)")
    return addr


@dataclass
class Settings:
    mode: str = "mock"                      # mock | testnet
    network: str = "testnet-10"
    rest: str = "https://api-tn10.kaspa.org"
    privkey: str = field(default="", repr=False)   # SECRET, never printed
    agent_addr: str = "kaspatest:qmockagent0000000000000000000000000000000000000000000000agent"
    server_addr: str = "kaspatest:qmockserver00000000000000000000000000000000000000000000server"
    prices: dict = field(default_factory=lambda: {"orderbook": 0.2, "volatility": 0.3})
    v1_prices: dict = field(default_factory=lambda: {"sentiment": 0.2, "brief": 0.25, "funding": 0.3})
    providers: list = field(default_factory=list)   # PROVIDERS=http://127.0.0.1:8403,... external kaspa402 sellers the agent may buy from
    price_mode: str = "static"              # static | dynamic (brief price +20% while the freshest headline is < 10 min old)
    strategy: str = "ma_cross"              # ma_cross | fused (agent cycle strategy)
    collect: bool = True                    # background collectors inside the server process
    collect_scale: float = 1.0              # multiplies collector intervals (tests/demo)
    min_conf: int = 0
    max_kas_per_hour: float = 20.0
    econ_margin: float = 1.5                # BUY only if expected value > cost * margin (sesamek/econ.py)
    econ_fee_kas: float = 0.002             # measured network fee of one payment, added to the signal price
    econ_redundant_min: float = 3.0         # same signal bought less than this many minutes ago = redundant
    econ_flat_vol: float = 0.0004           # 1m volatility below this = flat market, nothing to trade
    symbol: str = "KASUSDT"
    cycle_seconds: float = 25.0
    anchor_every: int = 3                   # auto-anchor merkle root every N decisions (0 = manual only)
    gemini_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-2.5-flash"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:1.5b"
    llm: str = "auto"                       # auto | gemini | ollama | rules
    market: str = "auto"                    # auto | synthetic
    port: int = 8402
    db_path: str = ":memory:"
    challenge_ttl: int = 120
    base_url: str = "http://127.0.0.1:8402"
    admin_token: str = field(default="", repr=False)   # SECRET: X-Admin-Token for /api/agent/*, /api/anchor, /api/demo/*
    demo_cooldown_s: float = 3.0
    mock_loopback_open: bool = False        # MOCK_LOOPBACK_OPEN=1 (./run.sh site): mock mode + loopback client skips the admin token
    demo_trust_loopback: bool = False       # DEMO_TRUST_LOOPBACK=1 (demo laptop): testnet + same-machine browser skips the token (budget/vault still apply)
    rl_challenge_per_min: int = 120         # 402 issuance per client
    rl_verify_per_min: int = 30             # payment verification attempts per client
    # --- chain hardening (KASPA_DEEP_ANALYSIS section 4). Real-network behaviour is UNTESTED until TN10 is funded.
    fee_floor: float = 100.0                # sompi/gram: fee rate = max(get_fee_estimate, this), never hardcoded
    fee_bucket: str = "normal"              # which get_fee_estimate bucket to read: priority | normal | low
    fee_headroom: float = 1.2               # exact pre-split UTXOs carry price + headroom * est. fee (rest is absorbed)
    exact_slack_sompi: int = 500_000        # a UTXO within [price+fee, price+fee+slack] counts as "exact" (no change)
    min_change_sompi: int = 20_000_000      # change path only if change >= this (default 0.2 KAS) and storage mass ok
    max_fee_sompi: int = 5_000_000          # refuse to sign a tx whose fee exceeds this (guards silent dust-burn)
    split_per_price: int = 4                # exact UTXOs created per signal price by split
    anchor_sompi: int = 20_000_000          # amount an anchor tx sends to the agent itself
    wrpc_verify: bool = False               # optional wRPC mempool lookup before REST in get_tx (REST stays default)
    mock_strict_utxo: bool = False          # mock chain enforces the same UTXO/storage-mass rules as testnet

    def explorer_tx(self, txid: str) -> str | None:
        if not txid or txid.startswith("mock_"):
            return None
        return f"https://explorer-tn10.kaspa.org/txs/{txid}"


def load_settings(env_path=None, environ=None) -> Settings:
    e = read_env_file(env_path)
    e.update(environ if environ is not None else os.environ)
    g = e.get
    if g("KASPA_NETWORK", "testnet-10") != "testnet-10":
        raise NetworkGuardError("REFUSED: KASPA_NETWORK must be testnet-10")
    s = Settings()
    s.mode = g("KASPA_MODE", "mock").lower()
    if s.mode not in ("mock", "testnet"):
        raise NetworkGuardError("KASPA_MODE must be mock or testnet")
    s.rest = g("KASPA_REST", s.rest).rstrip("/")
    if s.mode == "testnet":                 # testnet-10 only: reads (get_tx, balance, utxo) must not silently hit mainnet
        host = (urlparse(s.rest).hostname or "").lower()
        if not (("tn10" in host or "testnet" in host) and host != "api.kaspa.org"):
            raise NetworkGuardError(f"REFUSED: KASPA_REST host '{host}' is not a testnet-10 host (needs 'tn10' or 'testnet')")
    s.privkey = g("AGENT_PRIVKEY") or g("KASPA_PRIVKEY", "")
    if s.mode == "testnet":
        s.agent_addr = g("AGENT_ADDR") or g("KASPA_ADDRESS", "")
        s.server_addr = g("SERVER_ADDR") or s.agent_addr
        if not s.privkey or not s.agent_addr:
            raise NetworkGuardError("testnet mode needs KASPA_PRIVKEY/KASPA_ADDRESS in .env")
    else:
        s.agent_addr = g("AGENT_ADDR", s.agent_addr) if g("AGENT_ADDR", "").startswith("kaspatest:") else s.agent_addr
        s.server_addr = g("SERVER_ADDR", s.server_addr) if g("SERVER_ADDR", "").startswith("kaspatest:") else s.server_addr
    guard_address(s.agent_addr)
    guard_address(s.server_addr)
    s.prices = {"orderbook": float(g("PRICE_ORDERBOOK", 0.2)), "volatility": float(g("PRICE_VOLATILITY", 0.3))}
    s.v1_prices = {"sentiment": float(g("PRICE_SENTIMENT", 0.2)), "brief": float(g("PRICE_BRIEF", 0.25)),
                   "funding": float(g("PRICE_FUNDING", 0.3))}
    s.providers = [u.strip().rstrip("/") for u in g("PROVIDERS", "").split(",") if u.strip()]
    s.price_mode = g("PRICE_MODE", "static").lower()
    if s.price_mode not in ("static", "dynamic"):
        raise NetworkGuardError("PRICE_MODE must be static or dynamic")
    if s.mode == "testnet":
        low = {n: p for n, p in {**s.prices, **s.v1_prices}.items() if p < MIN_TESTNET_PRICE_KAS}
        if low:
            raise NetworkGuardError(
                f"REFUSED: price(s) {low} KAS below {MIN_TESTNET_PRICE_KAS} KAS. KIP-9 storage mass makes such a payment "
                "non-standard (rejected) on Kaspa L1; measured on TN10: 0.01 and 0.05 KAS cannot be paid, 0.2 KAS and up can.")
    s.strategy = g("STRATEGY", "ma_cross")
    s.collect = g("COLLECT", "1") not in ("0", "false", "no")
    s.collect_scale = float(g("COLLECT_SCALE", 1.0))
    s.min_conf = int(g("MIN_CONF", 0))
    s.max_kas_per_hour = float(g("MAX_KAS_PER_HOUR", 20))
    s.econ_margin = float(g("ECON_MARGIN", 1.5))
    s.econ_fee_kas = float(g("ECON_FEE_KAS", 0.002))
    s.econ_redundant_min = float(g("ECON_REDUNDANT_MIN", 3.0))
    s.econ_flat_vol = float(g("ECON_FLAT_VOL", 0.0004))
    s.symbol = g("SYMBOL", s.symbol)
    s.cycle_seconds = float(g("CYCLE_SECONDS", 25))
    s.anchor_every = int(g("ANCHOR_EVERY", 3))
    s.gemini_key = g("GEMINI_API_KEY", "")
    s.gemini_model = g("GEMINI_MODEL", s.gemini_model)
    s.ollama_url = g("OLLAMA_URL", s.ollama_url)
    s.ollama_model = g("OLLAMA_MODEL", s.ollama_model)
    s.llm = g("LLM", "auto")
    s.market = g("MARKET", "auto")
    s.port = int(g("PORT", 8402))
    s.db_path = g("DB_PATH", ":memory:" if s.mode == "mock" else str(ROOT / "ledger.db"))
    s.base_url = g("BASE_URL", f"http://127.0.0.1:{s.port}")
    s.admin_token = g("ADMIN_TOKEN", "")
    s.mock_loopback_open = g("MOCK_LOOPBACK_OPEN", "0").lower() in ("1", "true", "yes", "on")
    s.demo_trust_loopback = g("DEMO_TRUST_LOOPBACK", "0").lower() in ("1", "true", "yes", "on")
    s.demo_cooldown_s = float(g("DEMO_COOLDOWN_S", 3 if s.mode == "mock" else 15))
    s.rl_challenge_per_min = int(g("RL_CHALLENGE_PER_MIN", 120))
    s.rl_verify_per_min = int(g("RL_VERIFY_PER_MIN", 30))
    s.fee_floor = float(g("FEE_FLOOR_SOMPI_PER_GRAM", 100))
    s.fee_bucket = g("FEE_BUCKET", "normal").lower()
    if s.fee_bucket not in ("priority", "normal", "low"):
        raise NetworkGuardError("FEE_BUCKET must be priority, normal or low")
    s.fee_headroom = float(g("FEE_HEADROOM", 1.2))
    s.exact_slack_sompi = int(g("EXACT_SLACK_SOMPI", 500_000))
    s.min_change_sompi = int(round(float(g("MIN_CHANGE_KAS", 0.2)) * SOMPI))
    s.max_fee_sompi = int(g("MAX_FEE_SOMPI", 5_000_000))
    s.split_per_price = int(g("SPLIT_PER_PRICE", 4))
    s.anchor_sompi = int(round(float(g("ANCHOR_KAS", 0.2)) * SOMPI))
    s.wrpc_verify = g("WRPC_VERIFY", "0").lower() in ("1", "true", "yes", "on")
    s.mock_strict_utxo = g("MOCK_STRICT_UTXO", "0").lower() in ("1", "true", "yes", "on")
    return s
