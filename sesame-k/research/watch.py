"""Detect incoming payment: subscribe UTXO changes (+ polling fallback)."""
import asyncio, sys; sys.path.insert(0, "research")
from probe import load_env, connect
async def main(secs=8):
    addr = load_env()["KASPA_ADDRESS"]
    c = await connect()
    def on_evt(e): print("EVENT", e)   # {'type':'utxos-changed','data':{'added':[...],'removed':[...]}}
    c.add_event_listener("utxos-changed", on_evt)
    await c.subscribe_utxos_changed([addr])
    print("subscribed; polling balance:", await c.get_balance_by_address({"address": addr}))
    await asyncio.sleep(secs)
    await c.unsubscribe_utxos_changed([addr]); await c.disconnect(); print("ok")
asyncio.run(main())
