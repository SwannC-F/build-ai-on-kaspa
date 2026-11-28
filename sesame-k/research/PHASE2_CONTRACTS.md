# Phase 2 data contracts (FROZEN 28/11)

Source of truth: `sesamek/intel/contracts.py` (TypedDicts, `SCHEMAS` JSON-schema dicts, `validate(name, obj)`).
Rules: TN10 only, paper only, no exchange keys. Every module works offline (`KASPA_MODE=mock` / fixtures, `mock=True`).
Timestamps = UNIX seconds. Candles = `{t,o,h,l,c,v}` (same as `sesamek/market.py`). Scraping: RSS/REST, robots.txt, <=1 req/s/host, cache, 10 s timeout.
Per AGY review: no Reddit, no walk-forward tuning, 30-day price backtest, sentiment live only.

## Ownership (one builder per file, do not edit others)
| Module | Owner file | Test file |
|---|---|---|
| contracts | sesamek/intel/contracts.py (frozen) | tests/test_intel_contracts.py |
| news | sesamek/intel/news.py | tests/test_intel_news.py |
| sentiment | sesamek/intel/sentiment.py | tests/test_intel_sentiment.py |
| market | sesamek/intel/market_data.py | tests/test_intel_market_data.py |
| onchain | sesamek/intel/onchain.py | tests/test_intel_onchain.py |
| backtest + fuse | sesamek/intel/backtest.py | tests/test_intel_backtest.py |
| bridge + brief glue | sesamek/intel/sesame_bridge.py | tests/test_intel_sesame_bridge.py |

## Signatures
```
news.fetch_news(feeds=None, limit=30, mock=None, http=None, cache_dir=None) -> list[NewsItem]
sentiment.score_items(items, llm=None, mock=None) -> SentimentScore      # no llm/mock: keyword rules
market_data.fetch_market(symbol="KASUSDT", interval="1h", limit=720, exchange=None, mock=None, http=None) -> MarketSnapshot
onchain.fetch_chain_pulse(mock=None, http=None) -> ChainPulse
onchain.watch_whales(addresses=None, min_kas=100000, mock=None, http=None) -> list[WhaleEvent]
backtest.run_backtest(candles, fees_bps=10, slippage_bps=20, strategy="ma_cross", start_cash=10000.0) -> BacktestReport
backtest.fuse_signal(candles, sentiment, chain) -> FusedSignal            # weighted, explainable
sesame_bridge.load_sesame(path=None) -> SesameBridge   # .decide(candles, context) -> {action, confidence, reason}
sesame_bridge.build_brief(mock=None) -> Brief
```

## JSON examples
NewsItem `{"id":"a1b2c3d4e5f60718","source":"coindesk","title":"Kaspa ships upgrade","url":"https://...","published_ts":1795860000,"summary":"...","fetched_ts":1795860100}`

SentimentScore `{"score":0.82,"label":"BULLISH","catalyst":"upgrade","confidence":0.7,"summary":"Upgrade news.","source_ids":["a1b2c3d4e5f60718"]}`

MarketSnapshot `{"exchange":"mexc","symbol":"KASUSDT","interval":"1h","candles":[{"t":1795860000,"o":0.12,"h":0.121,"l":0.119,"c":0.12,"v":1500}],"ticker":{"bid":0.1199,"ask":0.1201,"last":0.12,"spread_bps":16.7},"ts":1795860100,"source":"fixture"}`

ChainPulse `{"hashrate":1.2e18,"daa_score":123456789,"difficulty":3.4e15,"fee_estimate":1.0,"price":0.12,"ts":1795860100,"network":"testnet-10"}`

WhaleEvent `{"address":"kaspatest:qq...","label":"exchange","direction":"out","amount_kas":250000.0,"txid":"ab12...","ts":1795860100}`

BacktestReport `{"equity_curve":[{"t":1,"equity":10000}],"buy_hold_curve":[{"t":1,"equity":10000}],"trades":[{"t":5,"side":"BUY","price":0.12,"qty":1000,"fee":0.12}],"fees_bps":10,"slippage_bps":20,"sharpe":0.9,"max_dd":0.08,"total_return":0.04,"period":{"start":1,"end":2592001,"days":30}}`

FusedSignal `{"action":"BUY","confidence":0.64,"components":{"momentum":0.5,"sentiment":0.8,"onchain":0.1},"explanation":"0.5*mom+0.35*sent+0.15*chain=0.52 > 0.3"}`

Brief `{"ts":..,"symbol":"KASUSDT","mode":"mock","market":{..},"chain":{..},"whales":[..],"news":[..<=10],"sentiment":{..},"signal":{..},"backtest":{..}|null,"disclaimer":"Paper trading on Kaspa TESTNET-10. Not financial advice."}`

## Endpoints (M9)
`/v1/sentiment` 0.01 KAS -> SentimentScore; `/v1/brief` 0.05 KAS -> Brief.
