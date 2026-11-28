"""Offline tests for the Ollama ADK model class and model selection (fake HTTP transport, no Ollama, no Gemini)."""
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

pytest.importorskip("google.adk")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SESAMEK_URL", "none")

from google.adk.models.llm_request import LlmRequest  # noqa: E402
from google.genai import types  # noqa: E402

from adk_agent.ollama_llm import OllamaLlm, messages_from_request, repair_tool_calls, tools_from_request  # noqa: E402


def make_req(user="hello", extra_contents=()):
    decl = types.FunctionDeclaration(
        name="buy_signal", description="Buy a signal",
        parameters=types.Schema(type="OBJECT", properties={"signal": types.Schema(type="STRING")}, required=["signal"]))
    decl2 = types.FunctionDeclaration(name="get_price_menu", description="Menu", parameters=types.Schema(type="OBJECT", properties={}))
    return LlmRequest(
        model="ollama/qwen2.5:1.5b",
        contents=[types.Content(role="user", parts=[types.Part(text=user)]), *extra_contents],
        config=types.GenerateContentConfig(system_instruction="be brief", tools=[types.Tool(function_declarations=[decl, decl2])]))


def fake(replies, seen):
    it = iter(replies)

    def handler(request: httpx.Request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=next(it))
    return httpx.MockTransport(handler)


def run_llm(llm, req):
    async def go():
        return [r async for r in llm.generate_content_async(req)]
    return asyncio.run(go())


def test_request_mapping():
    req = make_req("menu?", [
        types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name="get_price_menu", args={}))]),
        types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(name="get_price_menu", response={"ok": True}))]),
    ])
    msgs = messages_from_request(req)
    assert msgs[0] == {"role": "system", "content": "be brief"}
    assert msgs[1] == {"role": "user", "content": "menu?"}
    assert msgs[2]["role"] == "assistant" and msgs[2]["tool_calls"][0]["function"]["name"] == "get_price_menu"
    assert msgs[3]["role"] == "tool" and json.loads(msgs[3]["content"]) == {"ok": True}
    tools = tools_from_request(req)
    assert [t["function"]["name"] for t in tools] == ["buy_signal", "get_price_menu"]
    assert tools[0]["function"]["parameters"]["type"] == "object"
    assert tools[0]["function"]["parameters"]["properties"]["signal"]["type"] == "string"


def test_structured_tool_call_is_mapped():
    seen = []
    t = fake([{"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "buy_signal", "arguments": {"signal": "brief"}}}]}}], seen)
    llm = OllamaLlm(model="ollama/qwen2.5:1.5b", transport=t)
    (r,) = run_llm(llm, make_req())
    fc = r.content.parts[0].function_call
    assert fc.name == "buy_signal" and dict(fc.args) == {"signal": "brief"}
    assert seen[0]["model"] == "qwen2.5:1.5b" and seen[0]["stream"] is False
    assert seen[0]["options"]["num_predict"] <= 256 and seen[0]["tools"]


def test_text_json_tool_call_is_repaired():
    t = fake([{"message": {"role": "assistant", "content": '```json\n{"name": "get_price_menu", "arguments": {}}\n```'}}], [])
    (r,) = run_llm(OllamaLlm(model="ollama/x", transport=t), make_req())
    assert r.content.parts[0].function_call.name == "get_price_menu"


def test_nudge_retry_when_no_call():
    seen = []
    t = fake([{"message": {"role": "assistant", "content": "I think the menu is cheap."}},
              {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "get_price_menu", "arguments": {}}}]}}], seen)
    (r,) = run_llm(OllamaLlm(model="ollama/x", transport=t), make_req())
    assert r.content.parts[0].function_call.name == "get_price_menu"
    assert len(seen) == 2 and "tool call" in seen[1]["messages"][-1]["content"]


def test_final_text_after_tool_result_no_retry():
    seen = []
    t = fake([{"message": {"role": "assistant", "content": "The brief costs 0.25 KAS."}}], seen)
    req = make_req("q", [
        types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name="get_price_menu", args={}))]),
        types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(name="get_price_menu", response={"brief": 0.25}))])])
    (r,) = run_llm(OllamaLlm(model="ollama/x", transport=t), req)
    assert r.content.parts[0].text == "The brief costs 0.25 KAS." and len(seen) == 1


def test_unknown_tool_dropped_and_http_error_reported():
    assert repair_tool_calls('{"name": "rm_rf", "arguments": {}}', {"buy_signal"}) == []
    t = httpx.MockTransport(lambda r: httpx.Response(500, text="boom"))
    (r,) = run_llm(OllamaLlm(model="ollama/x", transport=t), make_req())
    assert r.error_code == "HTTPStatusError" and r.content is None


def test_model_selection():
    from adk_agent.agent import select_model
    m, label = select_model({"GEMINI_API_KEY": "x"})
    assert m == "gemini-2.5-flash" and label.startswith("gemini")
    m, _ = select_model({"GOOGLE_API_KEY": "x"})
    assert m == "gemini-2.5-flash"
    m, label = select_model({})
    assert isinstance(m, OllamaLlm) and m.model == "ollama/qwen2.5:1.5b" and label.startswith("ollama")
    m, _ = select_model({"GEMINI_API_KEY": "", "OLLAMA_MODEL": "ignored"})
    assert isinstance(m, OllamaLlm)
    m, label = select_model({"SESAMEK_ADK_MODEL": "gemini-2.5-pro", "GEMINI_API_KEY": "x"})
    assert m == "gemini-2.5-pro"


def test_scrub_removes_secrets(monkeypatch):
    from adk_agent.run_live import scrub
    monkeypatch.setenv("ADMIN_TOKEN", "supersecretvalue123")
    out = scrub('x supersecretvalue123 AIzaSyA1234567890123456789012345 "api_key": "abcdefgh12345"')
    assert "supersecretvalue123" not in out and "AIza" not in out and "abcdefgh12345" not in out
