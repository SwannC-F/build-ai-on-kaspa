"""Settings. Reads .env (never printed) then os.environ. TESTNET-10 only."""
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOMPI = 100_000_000


def read_env_file(path=None):
    d = {}
    p = Path(path) if path else ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip()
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
    v1_prices: dict = field(default_factory=lambda: {"sentiment": 0.01, "brief": 0.05})
    strategy: str = "ma_cross"              # ma_cross | fused (agent cycle strategy)
    collect: bool = True                    # background collectors inside the server process
    collect_scale: float = 1.0              # multiplies collector intervals (tests/demo)
    min_conf: int = 0
    max_kas_per_hour: float = 20.0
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
    rl_challenge_per_min: int = 120         # 402 issuance per client
    rl_verify_per_min: int = 30             # payment verification attempts per client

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
    s.v1_prices = {"sentiment": float(g("PRICE_SENTIMENT", 0.01)), "brief": float(g("PRICE_BRIEF", 0.05))}
    s.strategy = g("STRATEGY", "ma_cross")
    s.collect = g("COLLECT", "1") not in ("0", "false", "no")
    s.collect_scale = float(g("COLLECT_SCALE", 1.0))
    s.min_conf = int(g("MIN_CONF", 0))
    s.max_kas_per_hour = float(g("MAX_KAS_PER_HOUR", 20))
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
    s.demo_cooldown_s = float(g("DEMO_COOLDOWN_S", 3 if s.mode == "mock" else 15))
    s.rl_challenge_per_min = int(g("RL_CHALLENGE_PER_MIN", 120))
    s.rl_verify_per_min = int(g("RL_VERIFY_PER_MIN", 30))
    return s
