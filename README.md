# Build AI on Kaspa

Hackathon project, GDG EPITA, 28 November 2026.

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
