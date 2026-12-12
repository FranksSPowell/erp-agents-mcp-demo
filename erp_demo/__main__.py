"""Command line: python -m erp_demo "your question" [--json]"""

from __future__ import annotations

import argparse
import asyncio
import json

from .agents import ERPAssistant
from .data import build
from .llm import from_env


async def _main(questions: list[str], as_json: bool) -> None:
    llm = from_env()
    async with ERPAssistant(llm) as assistant:
        for q in questions:
            r = await assistant.ask(q)
            if as_json:
                print(json.dumps(r.to_dict(), indent=2, ensure_ascii=False))
            else:
                tools = ", ".join(t["name"] for t in r.tool_calls) or "none"
                print(f"\nQ: {q}\n[{llm.name}] route={r.route} tools={tools} {r.latency_s}s")
                print(f"A: {r.answer or r.error}")


def main() -> None:
    p = argparse.ArgumentParser(description="Ask the ERP assistant (data is invented).")
    p.add_argument("questions", nargs="*", help="one or more questions")
    p.add_argument("--json", action="store_true", help="print the full trace as JSON")
    p.add_argument("--rebuild-db", action="store_true", help="regenerate the demo database first")
    a = p.parse_args()
    if a.rebuild_db:
        print("Database:", build())
    qs = a.questions or ["What was our revenue last month?", "Which products are below their reorder point?",
                         "¿Cuánto nos debe The Copper Pot?"]
    asyncio.run(_main(qs, a.json))


if __name__ == "__main__":
    main()
