# DAG Throughput Report, Q4 2026 (fictional)

*DAG Weekly Research. Fictional content for a hackathon demo. Figures are illustrative, not real measurements.*

## Key findings
1. **Block rate held at 10 blocks per second** across the quarter on the simulated network, with no sustained drop during the three traffic spikes we modelled.
2. **Median inclusion time: 1.1 s.** 95th percentile: 2.4 s. The tail comes from wallets broadcasting to overloaded public nodes, not from consensus.
3. **Fees stayed under 0.003 KAS** for a simple payment in 98% of the sampled hours.
4. **Micropayments are the fastest-growing transaction type** in our model: +340% quarter on quarter, driven by AI agents paying per API call.

## What it means
Per-request payments by software agents only work if inclusion is near one second and fees are a fraction of the price. In this scenario both hold, which is why we expect agent payments to become the dominant small-transaction use case in 2027.

## Method (fictional)
Simulated traffic replay over 90 days, 12 public nodes, 3 regions.
