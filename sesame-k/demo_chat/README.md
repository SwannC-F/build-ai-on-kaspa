# Agent demo: an AI that pays for content and checks it

Split screen: on the left **DAG Weekly**, a fictional research site whose premium reports are behind an AI paywall
(kaspa402, x402 on Kaspa testnet-10). On the right, a chat with an agent that reads the site, pays for a report in
KAS when it is worth it, and checks the content against the hash the site published.

Three scenarios, one button each:

1. **Buy a report**: 402 → pays 0.2 KAS → report unlocked → hash matches → answer with the explorer link.
2. **Over budget**: the 5 KAS report is refused before any payment (limits enforced in code: 0.5 KAS per item, 1 KAS total).
3. **Tamper the site**: the site serves a modified report; the agent pays, sees the hash mismatch, and refuses to use it.

```bash
# mock (no wallet, no network)
uvicorn demo_chat.app:app --port 8430        # then open http://127.0.0.1:8430/demo

# real Kaspa testnet-10
DEMO_MODE=testnet DEMO_PAY_TO=kaspatest:... DEMO_WALLET_ENV=/path/to/buyer.env \
  uvicorn demo_chat.app:app --port 8430
```

`buyer.env` holds the paying wallet (`KASPA_MODE=testnet`, `KASPA_PRIVKEY`, `AGENT_ADDR`); never commit it.
Set `GEMINI_API_KEY` to run the agent on Gemini, or an OpenAI-compatible endpoint (`LLM_BASE_URL`, `LLM_API_KEY`,
`LLM_MODEL`, e.g. Featherless with `zai-org/GLM-5.2`; or point `DEMO_LLM_ENV` at a .env holding them). Without a key,
a scripted agent runs the same tools and the UI says so. Budget limits and the hash check are enforced in the tools:
tampered content is withheld from the model. DAG Weekly and its reports are fictional. Testnet only, not audited.
