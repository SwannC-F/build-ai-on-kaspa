from fastapi import FastAPI
from kaspa402 import Paywall

app = FastAPI()
pay = Paywall(app)   # mock by default; KASPA402_MODE=testnet KASPA402_PAY_TO=kaspatest:... for Kaspa testnet-10


@app.get("/joke")
@pay(price_kas=0.2)
async def joke():
    return {"joke": "A DAG walks into a bar. Ten blocks per second later, it has already left."}
