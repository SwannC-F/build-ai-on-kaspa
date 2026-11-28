# SESAME-K — Jury Angles & Q&A Sheet (Build AI on Kaspa)

## 4 Judging Pillars (Hit All 4 Explicitly)

1. **Kaspa Native Fit**: 10 BPS (~1–2 s visible confirmation) makes **synchronous per-HTTP-request L1 settlement** viable without payment channels; ultra-low fees make `0.01–0.2 KAS` micro-calls and per-batch Merkle anchoring economical; native tx `payload` field binds `request_id` (anti-replay) and anchors `SK1` + Merkle root.
2. **Finance x AI Rigor**: Market intelligence priced per call (`/v1/sentiment` 0.2 KAS, `/v1/brief` 0.25 KAS, `/signal/orderbook` 0.2 KAS); **PnL tracked net of signal data cost**; deterministic fusion (`0.5*momentum + 0.35*sentiment + 0.15*onchain`) separated from LLM narrative so every decision is reproducible and hashable.
3. **Verifiable Track Record**: Every decision is canonical-JSON hashed and Merkle-anchored on Kaspa (`SK1` + 32B root) — impossible to backdate or cherry-pick AI calls.
4. **Honesty & Safety**: Paper trading only, Testnet-10 only (`kaspa:` mainnet addresses refused at startup), zero exchange API keys, backtest transparently disables sentiment/on-chain to avoid lookahead bias (30d, 0.1% fees + 0.2% slippage, shown even if below buy-and-hold).

## Top 8 Jury Questions & Crisp Answers

1. **Why Kaspa instead of Ethereum L2 or Solana?**
   Kaspa L1 gives 10 BPS PoW finality (~1–2 s) with native transaction `payload` bytes and negligible fees—no sequencer centralization, no smart-contract gas overhead, and no off-chain channel setup just to pay 0.05 KAS for one API call.
2. **Can someone replay or steal a payment txid?**
   No. Each 402 challenge issues a one-time `request_id` (120 s TTL) that must appear inside the tx `payload`, paying `>= maxAmountRequired` to `payTo`; both `request_id` and `txid` are atomically marked used in SQLite.
3. **Is the AI making random/hallucinated trades?**
   No. The signal & fusion math (`0.5*mom + 0.35*sent + 0.15*onchain`, thresholds `±0.3`) is 100% deterministic and auditable. Gemini/Ollama decides *budget allocation* (which paid signals are worth buying) and writes the human explanation—whose hash is also anchored on-chain.
4. **Where does your SESAME bot fit?**
   `sesamek/intel/sesame_bridge.py` exposes a swappable `Strategy` interface (`STRATEGY=builtin|fused|sesame`). Our existing paper-trading engine plugs directly in without touching the x402 payment or anchoring rails.
5. **Why is sentiment excluded from the 30-day backtest?**
   Because we don't have clean historical timestamped sentiment for those 30 days—faking it would create lookahead bias. We honestly validate momentum with 0.1% fees + 0.2% slippage and show sentiment live only.
6. **What happens if Kaspa Testnet-10 or Gemini API is slow/down?**
   The LLM chain gracefully degrades `Gemini -> local Ollama (qwen2.5:1.5b) -> deterministic rules` so the trading loop never stalls. Chain verification polls REST with configurable `MIN_CONF`, and MOCK mode exercises the exact same verification logic with a visible orange badge.
7. **Who buys signals in the real world?**
   Autonomous trading agents, DAO treasuries, research bots, and signal marketplaces: any provider can gate an endpoint with HTTP 402 in 10 lines of middleware and get paid per call in KAS without onboarding/KYC/Stripe minimums.
8. **What's next after the hackathon?**
   Plug in the full SESAME strategy engine, open a multi-provider x402 signal marketplace (dynamic pricing by confidence/freshness), add multi-node verification, and consider mainnet only after a formal security audit.
