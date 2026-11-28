"""ADK model backed by a local Ollama server (/api/chat with tools). No extra dependency (httpx ships with ADK).

Maps ADK LlmRequest -> Ollama chat (system, user/assistant turns, tool_calls, tool results, function schemas) and the
Ollama reply -> LlmResponse (text or function_call parts). Small models often emit the call as JSON text instead of a
structured tool_call: `repair_tool_calls` recovers it, and one stricter retry is made if a tool is clearly needed.
"""
from __future__ import annotations

import json
import re
from typing import Any, AsyncGenerator, Optional

import httpx
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import ConfigDict

MAX_TOOL_RESULT_CHARS = 1500
NUDGE = ("Reply now with ONE tool call and no prose. Pick the most relevant tool from the list. "
         'Format: {"name": "<tool>", "arguments": {...}}')


def _schema_to_json(s: Any) -> dict:
    """genai Schema (or dict) -> JSON schema with lowercase types."""
    if s is None:
        return {"type": "object", "properties": {}}
    d = s.model_dump(exclude_none=True, mode="json") if hasattr(s, "model_dump") else dict(s)

    def low(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: (v.lower() if k == "type" and isinstance(v, str) else low(v)) for k, v in x.items()}
        if isinstance(x, list):
            return [low(i) for i in x]
        return x
    return low(d)


def _compact_schema(d: dict) -> dict:
    """Keep only what a small model needs: property names/types/enums (CPU prompt eval is the bottleneck)."""
    props = {}
    for k, v in (d.get("properties") or {}).items():
        props[k] = {kk: vv for kk, vv in v.items() if kk in ("type", "enum")} if isinstance(v, dict) else {}
    out = {"type": "object", "properties": props}
    if d.get("required"):
        out["required"] = d["required"]
    return out


def _short_desc(text: str, n: int = 60) -> str:
    first = re.split(r"(?<=\.)\s", " ".join((text or "").split()), maxsplit=1)[0]
    return first[:n]


def tools_from_request(req: LlmRequest) -> list[dict]:
    out = []
    for t in (req.config.tools if req.config and req.config.tools else []):
        for fd in getattr(t, "function_declarations", None) or []:
            params = fd.parameters_json_schema if getattr(fd, "parameters_json_schema", None) else _schema_to_json(fd.parameters)
            out.append({"type": "function", "function": {
                "name": fd.name, "description": _short_desc(fd.description), "parameters": _compact_schema(params)}})
    return out


def messages_from_request(req: LlmRequest) -> list[dict]:
    msgs: list[dict] = []
    si = req.config.system_instruction if req.config else None
    if si:
        text = si if isinstance(si, str) else "".join(p.text or "" for p in getattr(si, "parts", []) or [])
        if text:
            msgs.append({"role": "system", "content": text})
    for c in req.contents or []:
        role = "assistant" if c.role == "model" else "user"
        texts, calls, results = [], [], []
        for p in c.parts or []:
            if p.function_call:
                calls.append({"function": {"name": p.function_call.name, "arguments": dict(p.function_call.args or {})}})
            elif p.function_response:
                r = json.dumps(p.function_response.response, ensure_ascii=False, default=str)
                results.append({"role": "tool", "tool_name": p.function_response.name, "content": r[:MAX_TOOL_RESULT_CHARS]})
            elif p.text and not p.thought:
                texts.append(p.text)
        if calls:
            msgs.append({"role": "assistant", "content": "".join(texts), "tool_calls": calls})
        elif texts:
            msgs.append({"role": role, "content": "".join(texts)})
        msgs.extend(results)
    return msgs


def repair_tool_calls(content: str, tool_names: set[str]) -> list[dict]:
    """Recover tool calls a small model wrote as text: {"name":..,"arguments":..}, possibly fenced/<tool_call>-wrapped."""
    found = []
    for m in re.finditer(r"\{.*\}", content or "", re.S):
        blob = m.group(0)
        for cand in (blob, blob[: blob.rfind("}") + 1]):
            try:
                o = json.loads(cand)
            except Exception:
                continue
            objs = o if isinstance(o, list) else [o]
            for it in objs:
                if isinstance(it, dict):
                    name = it.get("name") or it.get("tool") or it.get("function")
                    if isinstance(name, dict):
                        it, name = name, name.get("name")
                    args = it.get("arguments", it.get("parameters", {}))
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            args = {}
                    if name in tool_names:
                        found.append({"function": {"name": name, "arguments": args if isinstance(args, dict) else {}}})
            break
    if not found:  # bare call syntax: tool_name() or tool_name{...}
        for n in sorted(tool_names, key=len, reverse=True):
            if re.search(rf"\b{re.escape(n)}\b\s*\(", content or ""):
                found.append({"function": {"name": n, "arguments": {}}})
                break
    return found


class OllamaLlm(BaseLlm):
    """ADK BaseLlm for a local Ollama. `transport` lets tests inject an httpx.MockTransport (offline)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    base_url: str = "http://127.0.0.1:11434"
    num_ctx: int = 4096
    num_predict: int = 256
    temperature: float = 0.0
    num_gpu: int = 0  # 0 = CPU only: the iGPU Vulkan backend produced degenerate output on long prompts (observed)
    timeout: float = 90.0
    retry_nudge: bool = True
    transport: Optional[Any] = None
    last_stats: dict = {}

    @classmethod
    def supported_models(cls) -> list[str]:
        return [r"ollama/.*"]

    async def _chat(self, msgs: list[dict], tools: list[dict]) -> dict:
        body = {"model": self.model.removeprefix("ollama/"), "messages": msgs, "stream": False,
                "options": {"num_ctx": self.num_ctx, "num_predict": self.num_predict, "temperature": self.temperature,
                              "num_gpu": self.num_gpu}, "keep_alive": "10m"}
        if tools:
            body["tools"] = tools
        async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout) as c:
            r = await c.post(f"{self.base_url}/api/chat", json=body)
            r.raise_for_status()
            return r.json()

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        tools = tools_from_request(llm_request)
        names = {t["function"]["name"] for t in tools}
        msgs = messages_from_request(llm_request)
        try:
            data = await self._chat(msgs, tools)
            msg = data.get("message") or {}
            calls = msg.get("tool_calls") or []
            content = msg.get("content") or ""
            repaired = False
            if not calls and names:
                calls = repair_tool_calls(content, names)
                repaired = bool(calls)
            awaiting_answer = bool(msgs) and msgs[-1]["role"] == "tool"
            if not calls and names and self.retry_nudge and not awaiting_answer:
                data = await self._chat(msgs + [{"role": "user", "content": NUDGE}], tools)
                msg = data.get("message") or {}
                calls = msg.get("tool_calls") or repair_tool_calls(msg.get("content") or "", names)
                content = msg.get("content") or content
                repaired = repaired or bool(calls)
            calls = [c for c in calls if (c.get("function") or {}).get("name") in names] if names else []
        except Exception as e:  # timeout / connection: surface as an ADK error response, the run continues
            yield LlmResponse(error_code=type(e).__name__, error_message=str(e) or type(e).__name__, turn_complete=True)
            return
        self.last_stats = {"repaired": repaired, "calls": len(calls)}
        if calls:
            parts = [types.Part(function_call=types.FunctionCall(
                name=c["function"]["name"], args=c["function"].get("arguments") or {})) for c in calls]
        else:
            parts = [types.Part(text=content or "(no answer)")]
        yield LlmResponse(content=types.Content(role="model", parts=parts), turn_complete=True)
