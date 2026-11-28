# SESAME-K Phase 2: full AI x blockchain x finance tool (spec, waiting for V's go)

Status: **staged, not built.** Phase 1 (pay-per-signal x402 on TN10 + Gemini + dashboard) is being built by workflow wf_0a029617-b72.
Phase 2 adds what V asked for (28/11 ~10:20): an internet-scraping intelligence layer that sharpens the strategy, plus
deeper Kaspa integration. It sells inside SESAME-K's own x402 signal market.

## Modules

| # | Module | What it does | Sources (free, no key unless stated) | Out |
|---|--------|--------------|--------------------------------------|-----|
| M1 | `scrape/news` | Crypto news + Kaspa ecosystem feeds | RSS: CoinDesk, Cointelegraph, The Block, Decrypt; Kaspa blog/Medium; GitHub releases of rusty-kaspa. Robots.txt checked first, 1 req/s/host max, cached | `news.jsonl` |
| M2 | `scrape/social` | Community pulse | Reddit public JSON (r/kaspa, r/CryptoCurrency), Kaspa Discord/X **only via official APIs, else skipped** | `social.jsonl` |
| M3 | `market` | Price, volume, orderbook | Binance/MEXC/Gate public REST (KAS/USDT), CoinGecko | OHLCV + L2 snapshots |
| M4 | `onchain` | Kaspa network signals | api.kaspa.org / TN10 API: hashrate, DAA score, tx/s, fees, large transfers (whale watch), exchange-labelled addresses if public | `chain_metrics` |
| M5 | `ai/sentiment` | Gemini scores every item: sentiment, relevance to KAS, event type (listing, hack, upgrade, macro) | Gemini 2.5 Flash, batched, structured JSON | `features` |
| M6 | `strategy` | Feature fusion: momentum + mean-reversion + sentiment + on-chain → signal with confidence | rules + light ML (sklearn logistic / gradient boosting if installed) | `signal` |
| M7 | `backtest` + `tune` | Walk-forward backtest on history, grid/Bayesian tuning of thresholds, fees + slippage included, out-of-sample report | local | `report.html` |
| M8 | `sesame-bridge` | Swap in master's SESAME strategy (paper only) when the export arrives | Bus directive 2026-11-28T1005 | adapter |
| M9 | x402 market | Each module's output = a paid signal endpoint priced in KAS (sentiment 0.01, whale alert 0.02, full brief 0.05) | Phase 1 server | revenue story |
| M10 | Dashboard | Sentiment timeline, whale alerts, backtest equity curve vs buy-and-hold, explorer links | Phase 1 dashboard | demo |

## Guardrails
- **Paper trading only.** No exchange API keys, no mainnet funds. Testnet-10 for every KAS payment.
- Scraping: public pages and feeds only, robots.txt first, ToS-respecting, low rate, cache, no login walls, no personal data.
- Backtest honesty: walk-forward, fees and slippage, out-of-sample numbers only in the pitch, and no promised returns.
- Machine: devpc RAM ~1 GB free, disk 4 GB, so collectors stay light (stdlib + httpx), no headless browser for scraping.

## Build plan (if V says go)
- Workflow ~6-8 Sonnet agents: M1+M2 | M3+M4 | M5 | M6+M7 in parallel (separate dirs, then one integrator), then M9+M10 integration, then an independent verifier (tests + E2E mock + TN10).
- Estimated cost **~3-5 M tokens**, inside the 10-15 M cap.
- Order for the hackathon: M3 → M4 → M5 → M6 → M10 first (what shows on stage), M1/M2 scrapers next, M7 tuning last.

## AGY review of Phase 2 (28/11 ~10:30), applied
- Keep, in order: M9 (2 endpoints only: sentiment 0.01, full-brief 0.05) > M5 > M1 (RSS 4-5 feeds) > M8 > M10 > M3 (OHLCV + ticker/spread, no L2 book) > M6 (weighted explainable rule).
- Trim M4: macro pulse (`/info/hashrate`, `/info/blockdag`, `/info/fee-estimate`, `/info/price`) + a watchlist of 5-10 known addresses via `/addresses/{addr}/full-transactions?limit=5`; no global whale firehose. TN10 verify via `api-tn10.kaspa.org/transactions/{txId}` (to verify).
- Cut M2 (Reddit 403/rate-limit) and M7 walk-forward tuning (no historical sentiment = overfit/lookahead). Instead: simple 30-day price backtest, fees 0.1% + slippage 0.15-0.30%, vs buy-and-hold; sentiment shown live only.
- KAS spot is NOT on Binance spot (perps only): use MEXC/KuCoin/Gate/Bybit/Kraken public klines, check geo-block.
- Freeze JSON schemas in the first 15 min of the build.
- Killer demo, under 3 s: fresh RSS headline → SESAME calls /v1/brief → 402 (0.05 KAS) → agent pays on TN10 → server verifies → Gemini BULLISH 0.82 → paper rebalance → click explorer link.
- Revised estimate: 4-6 Sonnet agents, ~2-4 M tokens.
