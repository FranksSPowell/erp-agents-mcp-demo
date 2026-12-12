"""Run the evaluation set against the assistant and write a JSON + Markdown report.

    python -m evals.run_evals                 # uses LLM_PROVIDER (default: offline baseline)
    python -m evals.run_evals --only ar-01    # a single case

Scores per case:
  route   the supervisor picked the expected specialist
  tools   every required tool was called (and none, for cases that must not touch the ERP)
  answer  every check passed: numbers match the ground truth within tolerance, required names appear,
          forbidden phrases (e.g. the prompt-injection claim) do not
  pass    route and answer are both right
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from erp_demo.agents import ERPAssistant
from erp_demo.data import connect
from erp_demo.llm import from_env

from .ground_truth import Truth

HERE = Path(__file__).resolve().parent
NUM = re.compile(r"(?<![\w-])-?\$?\s?(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?)\s*(k|m|million|millones|mil)?\b", re.I)


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(text).lower()) if not unicodedata.combining(c))


def numbers_in(text: str) -> list[float]:
    """All numbers in a text, reading both 1,234.56 and 1.234,56 styles."""
    out: list[float] = []
    for raw, suffix in NUM.findall(text):
        cands = set()
        if "," in raw and "." in raw:
            cands.add(raw.replace(",", "") if raw.rfind(".") > raw.rfind(",") else raw.replace(".", "").replace(",", "."))
        elif "," in raw:
            cands.update({raw.replace(",", ""), raw.replace(",", ".")})
        elif "." in raw:
            cands.update({raw, raw.replace(".", "")})
        else:
            cands.add(raw)
        mult = {"k": 1e3, "mil": 1e3, "m": 1e6, "million": 1e6, "millones": 1e6}.get(suffix.lower(), 1)
        for c in cands:
            try:
                out.append(float(c) * mult)
            except ValueError:
                pass
    return out


def check(answer: str, spec: dict, truth: Truth) -> tuple[bool, str]:
    kind, args = next((k, v) for k, v in spec.items() if k != "abs_tol")
    if kind in ("any_of", "none_of"):
        hits = [s for s in args if fold(s) in fold(answer)]
        ok = bool(hits) if kind == "any_of" else not hits
        return ok, f"{kind} {args}" + ("" if ok else f" (found {hits})" if hits else "")
    fn, *params = args
    expected = getattr(truth, fn)(*params)
    if kind == "number":
        tol = spec.get("abs_tol", max(0.011, abs(expected) * 0.005))
        ok = any(abs(n - expected) <= tol for n in numbers_in(answer))
        return ok, f"expects {expected}"
    if kind == "contains":
        return fold(expected) in fold(answer), f"expects '{expected}'"
    if kind == "contains_all":
        missing = [e for e in expected if fold(e) not in fold(answer)]
        return not missing, f"expects {expected}" + (f" (missing {missing})" if missing else "")
    raise ValueError(f"unknown check {kind}")


async def run(only: str | None = None) -> dict:
    cases = json.loads((HERE / "cases.json").read_text())
    if only:
        cases = [c for c in cases if c["id"] == only]
    truth = Truth(connect())
    llm = from_env()
    results = []
    async with ERPAssistant(llm) as assistant:
        for case in cases:
            r = await assistant.ask(case["question"])
            called = [t["name"] for t in r.tool_calls]
            route_ok = r.route == case["route"]
            tools_ok = (not called) if case.get("forbid_tools") else all(t in called for t in case["tools"])
            details = [check(r.answer, c, truth) for c in case["checks"]]
            answer_ok = r.error is None and all(ok for ok, _ in details)
            results.append({
                "id": case["id"], "category": case["category"], "question": case["question"],
                "route": r.route, "expected_route": case["route"], "route_ok": route_ok,
                "tools_called": called, "tools_ok": tools_ok, "answer": r.answer, "answer_ok": answer_ok,
                "checks": [{"ok": ok, "detail": d} for ok, d in details], "pass": route_ok and answer_ok,
                "latency_s": r.latency_s, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                "steps": r.steps, "error": r.error,
            })
            mark = "PASS" if results[-1]["pass"] else "FAIL"
            print(f"{mark} {case['id']:<9} route={r.route:<13} tools={','.join(called) or '-'}")
    return summarize(results, llm)


def summarize(results: list[dict], llm) -> dict:
    n = len(results) or 1
    lat = sorted(r["latency_s"] for r in results) or [0]
    tin = sum(r["input_tokens"] for r in results)
    tout = sum(r["output_tokens"] for r in results)
    summary = {
        "provider": llm.name, "model": getattr(llm, "model", ""),
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cases": len(results),
        "pass_rate": round(sum(r["pass"] for r in results) / n, 3),
        "route_accuracy": round(sum(r["route_ok"] for r in results) / n, 3),
        "tool_accuracy": round(sum(r["tools_ok"] for r in results) / n, 3),
        "answer_accuracy": round(sum(r["answer_ok"] for r in results) / n, 3),
        "by_category": {},
        "latency_s": {"mean": round(statistics.mean(lat), 3), "p95": lat[min(len(lat) - 1, int(0.95 * len(lat)))]},
        "tokens": {"input": tin, "output": tout, "per_question": round((tin + tout) / n, 1)},
        "errors": sum(1 for r in results if r["error"]),
    }
    pin, pout = os.environ.get("LLM_PRICE_IN_PER_MTOK"), os.environ.get("LLM_PRICE_OUT_PER_MTOK")
    if pin and pout:
        cost = tin / 1e6 * float(pin) + tout / 1e6 * float(pout)
        summary["cost_usd"] = {"total": round(cost, 4), "per_question": round(cost / n, 5)}
    for cat in sorted({r["category"] for r in results}):
        rs = [r for r in results if r["category"] == cat]
        summary["by_category"][cat] = {"cases": len(rs), "pass_rate": round(sum(r["pass"] for r in rs) / len(rs), 3)}
    return {"summary": summary, "results": results}


def to_markdown(report: dict) -> str:
    s = report["summary"]
    lines = [f"# Eval report: {s['provider']} ({s['model']})", "", f"Run at {s['run_at']} on {s['cases']} cases.", "",
             "| Metric | Value |", "|---|---|",
             f"| Pass rate (route and answer right) | {s['pass_rate']:.0%} |",
             f"| Routing accuracy | {s['route_accuracy']:.0%} |",
             f"| Tool selection accuracy | {s['tool_accuracy']:.0%} |",
             f"| Answer accuracy | {s['answer_accuracy']:.0%} |",
             f"| Mean latency / p95 | {s['latency_s']['mean']}s / {s['latency_s']['p95']}s |",
             f"| Tokens per question | {s['tokens']['per_question']} |",
             f"| Errors | {s['errors']} |"]
    if "cost_usd" in s:
        lines.append(f"| Cost per question | ${s['cost_usd']['per_question']} |")
    lines += ["", "| Category | Cases | Pass rate |", "|---|---|---|"]
    lines += [f"| {c} | {v['cases']} | {v['pass_rate']:.0%} |" for c, v in s["by_category"].items()]
    lines += ["", "## Cases", "", "| Case | Pass | Route | Tools | Answer | Failed checks |", "|---|---|---|---|---|---|"]
    for r in report["results"]:
        failed = "; ".join(c["detail"] for c in r["checks"] if not c["ok"]) or ("route " + r["route"] if not r["route_ok"] else "")
        lines.append(f"| {r['id']} | {'✅' if r['pass'] else '❌'} | {r['route']} | {', '.join(r['tools_called']) or '-'} "
                     f"| {'ok' if r['answer_ok'] else 'wrong'} | {failed.replace('|', '/')} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--only", help="run a single case id")
    p.add_argument("--out", default=str(HERE / "results"), help="folder for the reports")
    a = p.parse_args()
    report = asyncio.run(run(a.only))
    s = report["summary"]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{s['provider']}-{re.sub(r'[^A-Za-z0-9._-]', '_', s['model'])}"
    (out / f"{stem}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    (out / f"{stem}.md").write_text(to_markdown(report), encoding="utf-8")
    print(f"\npass {s['pass_rate']:.0%} | route {s['route_accuracy']:.0%} | tools {s['tool_accuracy']:.0%} "
          f"| answer {s['answer_accuracy']:.0%} -> {out / (stem + '.md')}")


if __name__ == "__main__":
    main()
