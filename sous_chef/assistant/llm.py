"""LLM backends behind one tiny interface so local/cloud/fake are swappable.

The assistant only ever asks a backend to (a) pick ONE tool + arguments, or (b) write a short plain-text answer.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, Protocol


class LLMError(Exception):
    """The model could not be reached or returned something unusable (message is user-presentable)."""


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class LLMReply:
    text: str = ""
    tool_call: ToolCall | None = None


def salvage_tool_call(text: str, tools: list[dict] | None) -> ToolCall | None:
    """Small models sometimes write the call as JSON *text* (even with typos like `""parameters"`).
    Recover it if it names one of the offered tools."""
    import json
    import re
    if not text or not tools:
        return None
    names = {t["function"]["name"] for t in tools}
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    raw = m.group(0)
    for candidate in (raw, re.sub(r'""+(\w+)"', r'"\1"', raw)):
        try:
            obj = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("name") in names:
            args = obj.get("parameters", obj.get("arguments", {}))
            return ToolCall(obj["name"], args if isinstance(args, dict) else {})
    return None


class LLMBackend(Protocol):
    name: str

    def chat(self, messages: list[dict], tools: list[dict] | None = None, max_tokens: int = 300) -> LLMReply: ...


DEFAULT_MODEL = "llama3.2:3b"


class OllamaBackend:
    """Local Ollama server (http://127.0.0.1:11434). No data leaves the machine."""

    def __init__(self, model: str | None = None, host: str | None = None, timeout: float = 180.0):
        self.model = model or os.environ.get("SOUS_CHEF_MODEL", DEFAULT_MODEL)
        self.host = (host or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        self.timeout = timeout
        self.name = f"ollama:{self.model}"

    def chat(self, messages, tools=None, max_tokens=300) -> LLMReply:
        import requests
        body = {"model": self.model, "messages": messages, "stream": False,
                # temperature 0 can make small models loop; a little randomness is safer
                "options": {"temperature": 0.1, "num_predict": max_tokens}}
        if tools:
            body["tools"] = tools
        try:
            resp = requests.post(f"{self.host}/api/chat", json=body, timeout=self.timeout)
        except requests.ConnectionError as e:
            raise LLMError("I can't reach the local model (Ollama isn't running). Start it with `ollama serve`.") from e
        except requests.Timeout as e:
            raise LLMError("The local model took too long to answer. Try again, or use a smaller model.") from e
        if resp.status_code == 404:
            raise LLMError(f"Model '{self.model}' isn't installed. Run `ollama pull {self.model}`.")
        if resp.status_code != 200:
            raise LLMError(f"The local model failed ({resp.status_code}). Try again.")
        msg = resp.json().get("message") or {}
        call = None
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                import json
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            if fn.get("name"):
                call = ToolCall(fn["name"], args if isinstance(args, dict) else {})
                break
        text = (msg.get("content") or "").strip()
        if call is None and tools:
            call = salvage_tool_call(text, tools)
            if call:
                text = ""
        return LLMReply(text=text, tool_call=call)


@dataclass
class FakeBackend:
    """Scripted backend for tests. `script` is a list of LLMReply/ToolCall/str, or a callable(messages, tools)."""
    script: list | Callable = field(default_factory=list)
    name: str = "fake"
    calls: list = field(default_factory=list)

    def chat(self, messages, tools=None, max_tokens=300) -> LLMReply:
        self.calls.append({"messages": messages, "tools": tools})
        item = self.script(messages, tools) if callable(self.script) else (self.script.pop(0) if self.script else "")
        if isinstance(item, Exception):
            raise item
        if isinstance(item, ToolCall):
            return LLMReply(tool_call=item)
        if isinstance(item, str):
            return LLMReply(text=item)
        return item


def make_backend(kind: str | None = None) -> LLMBackend:
    kind = (kind or os.environ.get("SOUS_CHEF_LLM", "ollama")).lower()
    if kind == "ollama":
        return OllamaBackend()
    if kind == "fake":
        return FakeBackend()
    raise ValueError(f"unknown LLM backend '{kind}' (use 'ollama')")
