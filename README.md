# Build AI on Kaspa

Hackathon project, GDG EPITA, 28 November 2026.

**SESAME-K** (`sesame-k/`): an AI trading agent that pays for each market signal with a Kaspa testnet-10 micropayment (HTTP 402), paper trading only. Includes an MCP server and a Google ADK agent. Architecture: ADK agent (Gemini) -> MCP tools -> SESAME-K x402 server -> Kaspa testnet-10. See `sesame-k/README.md`; quick start `cd sesame-k && ./run.sh test && ./run.sh killer-demo`.

The setup below is for the JS/Python Kaspa SDKs (`npm run smoke` checks the JS SDK on testnet-10).

## Setup

JS SDK: the official Kaspa WASM SDK v2.1.0 (the npm `kaspa` packages are stuck at 0.13).
Download `kaspa-wasm32-sdk-v2.1.0.zip` from
https://github.com/kaspanet/rusty-kaspa/releases/tag/v2.1.0, extract it next to this repo as
`../kaspa-js-sdk/`, then:

```bash
npm install
```

Python SDK:

```bash
python3 -m venv .venv && .venv/bin/pip install kaspa
```

Network: `testnet-10`.
