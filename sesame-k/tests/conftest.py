import asyncio
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sesamek.app import create_app  # noqa: E402
from sesamek.config import load_settings  # noqa: E402

ENV = {"KASPA_MODE": "mock", "MARKET": "synthetic", "LLM": "rules", "ANCHOR_EVERY": "0", "DB_PATH": ":memory:"}


def make(**over):
    s = load_settings(env_path="/nonexistent", environ={**ENV, **{k: str(v) for k, v in over.items()}})
    holder = {}
    app = create_app(s, agent_client=None)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    from sesamek.agent import Agent
    app.state.sk.agent = Agent(app.state.sk, client)
    return app.state.sk, client


@pytest.fixture
def run():
    return asyncio.run
