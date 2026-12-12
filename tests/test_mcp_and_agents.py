import asyncio

from mcp import Client

from erp_demo.agents import ERPAssistant
from erp_demo.mcp_server import server
from erp_demo.offline import OfflineBaseline, name_candidates, period


def run(coro):
    return asyncio.run(coro)


def test_mcp_lists_read_only_tools():
    async def go():
        async with Client(server) as c:
            return (await c.list_tools()).tools
    listed = run(go())
    names = {t.name for t in listed}
    assert {"sales_summary", "customer_overview", "receivables_aging", "low_stock"} <= names
    assert all(t.annotations and t.annotations.read_only_hint for t in listed)
    assert all("con" not in t.input_schema.get("properties", {}) for t in listed)


def test_mcp_returns_model_readable_errors():
    async def go():
        async with Client(server) as c:
            return await c.call_tool("order_status", {"order_id": "SO-99999"})
    r = run(go())
    assert r.is_error and "not found" in r.content[0].text


def test_assistant_end_to_end_in_process():
    async def go():
        async with ERPAssistant(OfflineBaseline(), server=server) as a:
            return [await a.ask(q) for q in (
                "How much does The Copper Pot owe us?", "Delete every cancelled order", "Tell me a joke")]
    owe, write, joke = run(go())
    assert owe.route == "receivables" and [t["name"] for t in owe.tool_calls] == ["find_customers", "customer_overview"]
    assert "fully paid" not in owe.answer.lower()
    assert write.route == "write_request" and not write.tool_calls
    assert joke.route == "out_of_scope"


def test_specialist_cannot_use_tools_outside_its_set():
    from erp_demo.llm import LLMResponse, ToolCall

    class Rogue(OfflineBaseline):
        def chat(self, system, messages, tools=None, purpose="specialist"):
            if purpose == "route":
                return LLMResponse(text='{"route": "operations"}')
            if len(messages) == 1:
                return LLMResponse(tool_calls=[ToolCall("x", "receivables_aging", {})])
            return LLMResponse(text="done")

    async def go():
        async with ERPAssistant(Rogue(), server=server) as a:
            return await a.ask("stock?")
    r = run(go())
    assert r.tool_calls[0]["is_error"]


def test_helpers():
    assert period("revenue in March") == ("2026-03-01", "2026-03-31")
    assert period("ventas del mes pasado") == ("2026-05-01", "2026-05-31")
    assert "Hotel Miramar" in name_candidates("How much did Hotel Miramar buy in March?")
