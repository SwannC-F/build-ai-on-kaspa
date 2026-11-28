# SESAME-K — Demo Runbook & Plan B (Build AI on Kaspa, 2026-11-28)

## Quick Start Commands (in `~/dev/kaspa-hack`)

```bash
# 1. Verify full test suite (~3 s, offline/mock)
./run.sh test

# 2. Launch dashboard & signal server (default: mock mode on :8402)
./run.sh run-server

# 3. Real Kaspa Testnet-10 mode (once AGENT_ADDRESS is funded via https://faucet-tn10.kaspanet.io/)
KASPA_MODE=testnet ./run.sh run-server

# 4. One-shot headless Killer Demo (< 3 s)
./run.sh killer-demo

# 5. STAGE DEMO (real testnet-10, ~65 s, ~1 KAS, falls back automatically to the replay)
./run.sh stage
# Plan B: recorded real proofs + same flow in mock, REPLAY / MOCK banner
./run.sh stage-replay
```

## Live Stage Flow (90 s inside the 3-min pitch)

1. **Show raw HTTP 402** in terminal:
   ```bash
   curl -i http://127.0.0.1:8402/signal/orderbook
   ```
   Point out `402 Payment Required`, `payTo` (`kaspatest:...`), `maxAmountRequired` (sompi), and `extra.request_id` (payload binding — anti-replay & anti-front-run).
2. **Killer Demo** on dashboard (`http://127.0.0.1:8402/`):
   - Click **Brief (0.25 KAS)** (or `/v1/brief`): fresh RSS headline -> 402 -> Kaspa TN10 tx -> server verifies on-chain -> fused signal (`0.5*momentum + 0.35*sentiment + 0.15*onchain`) + Gemini explanation -> paper rebalance -> click TN10 explorer link (`https://explorer-tn10.kaspa.org/txs/<txid>`).
3. **Budgeted Agent & Burst**:
   - Click **Step now** (Gemini decides which paid signals are worth their KAS price) -> **Burst x5** (5 rapid paid calls showing 10 BPS throughput).
4. **Verifiable Track Record**:
   - Click **Anchor audit root** -> 32-byte Merkle root (`SK1` + root) tx -> click **Verify hash** -> green **MATCH**.
5. **Auto Mode & Honest Metrics**:
   - Toggle **Auto**, show gross PnL vs net-of-signal-cost PnL and 30-day momentum-only backtest card (fees 0.1% + slippage 0.2%).

## Plan B Checklist (Record & Drop Into This Folder Before Pitch)

- [ ] 60 s screen recording of a clean live run (`demo-backup-60s.mp4`)
- [x] Real full run logged: pitch/stage-run-1212.log (5 txids in txids-tn10.txt)
- [ ] 3 verified Kaspa Testnet-10 txids (payment + brief + anchor) saved in `txids-tn10.txt` with explorer URLs
- [ ] Screenshot of green `Verify -> MATCH` + dashboard equity curve (`verify-match.png`)
- [ ] If Wi-Fi / TN10 drops on stage: run `KASPA_MODE=mock ./run.sh run-server`, state honestly that the orange **MOCK** badge is active (exact same 402 verification & anchor code path)
- [ ] Open slides fullscreen directly from `02-Pitch/deck.html` (`←`/`→`, `F` fullscreen)
