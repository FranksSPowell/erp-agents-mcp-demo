"""Checks the Anthropic and OpenAI-compatible adapters against a local fake API (no network, no key)."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from erp_demo.agents import ERPAssistant
from erp_demo.llm import AnthropicLLM, OpenAICompatibleLLM
from erp_demo.mcp_server import server


def fake_api(script):
    """Serve scripted responses; each request body is passed to the next script step."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            seen.append(body)
            out = json.dumps(script[len(seen) - 1](body)).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(out)

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, seen


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


def ask(llm, q):
    async def go():
        async with ERPAssistant(llm, server=server) as a:
            return await a.ask(q)
    return asyncio.run(go())


def test_anthropic_adapter_tool_loop():
    def final(body):
        balance = json.loads(body["messages"][-1]["content"][0]["content"])["open_balance"]
        return {"content": [{"type": "text", "text": f"They owe ${balance:,.2f}."}], "usage": {"input_tokens": 9, "output_tokens": 3}}
    httpd, seen = fake_api([
        lambda b: {"content": [{"type": "text", "text": '{"route": "receivables"}'}]},
        lambda b: {"content": [{"type": "tool_use", "id": "t1", "name": "find_customers", "input": {"query": "copper"}}]},
        lambda b: {"content": [{"type": "tool_use", "id": "t2", "name": "customer_overview", "input": {"customer_id": "C009"}}]},
        final,
    ])
    r = ask(AnthropicLLM("fake", "key", f"http://127.0.0.1:{httpd.server_port}"), "How much does The Copper Pot owe?")
    httpd.shutdown()
    assert r.route == "receivables" and r.error is None
    assert [t["name"] for t in r.tool_calls] == ["find_customers", "customer_overview"]
    assert "$4,586.45" in r.answer
    assert seen[1]["tools"] and all(t["name"] != "low_stock" for t in seen[1]["tools"])  # allow-list applied
    assert r.input_tokens == 9


def test_openai_compatible_adapter_tool_loop():
    args = json.dumps({"start_date": "2026-05-01", "end_date": "2026-05-31"})
    httpd, seen = fake_api([
        lambda b: {"choices": [{"message": {"content": '{"route": "sales"}'}}]},
        lambda b: {"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "sales_summary", "arguments": args}}]}}]},
        lambda b: {"choices": [{"message": {"content": "Revenue was $%s." % json.loads(b["messages"][-1]["content"])["total"]["revenue"]}}]},
    ])
    r = ask(OpenAICompatibleLLM("fake", "", f"http://127.0.0.1:{httpd.server_port}/v1"), "Revenue last month?")
    httpd.shutdown()
    assert r.route == "sales" and r.tool_calls[0]["name"] == "sales_summary"
    assert "26726.5" in r.answer
    assert seen[2]["messages"][-1]["role"] == "tool"
