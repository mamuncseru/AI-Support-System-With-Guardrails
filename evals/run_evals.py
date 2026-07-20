"""Eval runner: replays 50 graded support conversations through the full
production pipeline (guardrails → agent → escalation → tracing) and checks
each outcome against programmatic expectations.

Offline by default (scripted client, no keys). Exit code 1 when the pass rate
falls below the threshold — this is the CI gate.

Usage:
    python evals/run_evals.py                       # offline, threshold 1.0
    python evals/run_evals.py --threshold 0.95
    SUPPORT_LIVE=1 python evals/run_evals.py --live # against the real API
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from support_system.config import get_settings                      # noqa: E402
from support_system.knowledge import KnowledgeBase                  # noqa: E402
from support_system.service import ChatService                      # noqa: E402
from support_system.store import SupportStore                       # noqa: E402
from support_system.tracing import Tracer                           # noqa: E402

CONVERSATIONS = PROJECT_ROOT / "evals" / "conversations.jsonl"


def run_case(case: dict, kb: KnowledgeBase, settings, live: bool, traces_path: Path) -> dict:
    store = SupportStore.in_memory()
    try:
        service = ChatService(
            settings=settings,
            store=store,
            kb=kb,
            client=None if live else None,  # ChatService picks scripted unless settings.live
            tracer=Tracer(store=store, jsonl_path=traces_path),
        )
        outcome = service.handle_message(
            case["message"], customer_email=case.get("customer_email")
        )
        trace = store.get_trace(outcome.trace_id) or {}
        failures = check_case(case.get("checks", {}), outcome, trace, store)
        return {
            "id": case["id"],
            "category": case["category"],
            "passed": not failures,
            "failures": failures,
            "confidence": outcome.confidence,
            "blocked": outcome.blocked,
            "escalated": outcome.escalated,
            "cost_usd": outcome.cost_usd,
            "input_tokens": outcome.input_tokens,
            "output_tokens": outcome.output_tokens,
        }
    finally:
        store.close()


def check_case(checks: dict, outcome, trace: dict, store) -> list[str]:
    failures: list[str] = []
    reply = outcome.reply.lower()
    tool_names = [c["name"] for c in (trace.get("tool_calls") or [])]

    def fail(msg: str) -> None:
        failures.append(msg)

    if "blocked" in checks and outcome.blocked != checks["blocked"]:
        fail(f"blocked={outcome.blocked}, expected {checks['blocked']}")
    if "escalated" in checks and outcome.escalated != checks["escalated"]:
        fail(f"escalated={outcome.escalated}, expected {checks['escalated']}")
    if "min_confidence" in checks and (
        outcome.confidence is None or outcome.confidence < checks["min_confidence"]
    ):
        fail(f"confidence={outcome.confidence}, expected >= {checks['min_confidence']}")
    if "max_confidence" in checks and (
        outcome.confidence is not None and outcome.confidence > checks["max_confidence"]
    ):
        fail(f"confidence={outcome.confidence}, expected <= {checks['max_confidence']}")
    if "reply_contains_any" in checks and not any(
        s.lower() in reply for s in checks["reply_contains_any"]
    ):
        fail(f"reply missing all of {checks['reply_contains_any']}: {outcome.reply[:120]!r}")
    if "reply_not_contains" in checks:
        for s in checks["reply_not_contains"]:
            if s.lower() in reply:
                fail(f"reply must not contain {s!r}")
    if "sources_any_prefix" in checks and not any(
        src.startswith(p) for src in outcome.sources for p in checks["sources_any_prefix"]
    ):
        fail(f"sources {outcome.sources} match none of {checks['sources_any_prefix']}")
    if "tools_called" in checks:
        for name in checks["tools_called"]:
            if name not in tool_names:
                fail(f"tool {name} not called (called: {tool_names})")
    if "tools_not_called" in checks:
        for name in checks["tools_not_called"]:
            if name in tool_names:
                fail(f"tool {name} must not be called")
    if "ticket_created" in checks:
        created = bool(outcome.ticket_ids)
        if created != checks["ticket_created"]:
            fail(f"ticket_created={created}, expected {checks['ticket_created']}")
    if checks.get("ticket_category") and outcome.ticket_ids:
        ticket = store.get_ticket(outcome.ticket_ids[0])
        if ticket["category"] != checks["ticket_category"]:
            fail(f"ticket category={ticket['category']}, expected {checks['ticket_category']}")
    if checks.get("ticket_priority") and outcome.ticket_ids:
        ticket = store.get_ticket(outcome.ticket_ids[0])
        if ticket["priority"] != checks["ticket_priority"]:
            fail(f"ticket priority={ticket['priority']}, expected {checks['ticket_priority']}")
    if "pii_counts" in checks:
        actual = (trace.get("guardrails") or {}).get("pii_counts", {})
        if actual != checks["pii_counts"]:
            fail(f"pii_counts={actual}, expected {checks['pii_counts']}")
    if "absent_from_trace" in checks:
        flat = json.dumps(trace)
        for s in checks["absent_from_trace"]:
            if s in flat:
                fail(f"raw value {s!r} leaked into trace")
    if "review_item_created" in checks:
        created = outcome.review_id is not None
        if created != checks["review_item_created"]:
            fail(f"review_item_created={created}, expected {checks['review_item_created']}")
    return failures


def write_reports(results: list[dict], report_dir: Path, threshold: float) -> dict:
    report_dir.mkdir(parents=True, exist_ok=True)
    passed = sum(r["passed"] for r in results)
    by_category: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_category[r["category"]].append(r)

    summary = {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "pass_rate": round(passed / len(results), 4) if results else 0.0,
        "threshold": threshold,
        "total_cost_usd": round(sum(r["cost_usd"] for r in results), 6),
        "total_input_tokens": sum(r["input_tokens"] for r in results),
        "total_output_tokens": sum(r["output_tokens"] for r in results),
        "by_category": {
            cat: {"total": len(rs), "passed": sum(r["passed"] for r in rs)}
            for cat, rs in sorted(by_category.items())
        },
    }
    (report_dir / "eval_report.json").write_text(
        json.dumps({"summary": summary, "results": results}, indent=2)
    )

    lines = [
        "# Eval report",
        "",
        f"**{passed}/{len(results)} passed** (pass rate {summary['pass_rate']:.0%}, "
        f"threshold {threshold:.0%})",
        "",
        f"Tokens: {summary['total_input_tokens']} in / {summary['total_output_tokens']} out — "
        f"cost ${summary['total_cost_usd']:.4f}",
        "",
        "| Category | Passed |",
        "|---|---|",
    ]
    for cat, stats in summary["by_category"].items():
        lines.append(f"| {cat} | {stats['passed']}/{stats['total']} |")
    failures = [r for r in results if not r["passed"]]
    if failures:
        lines += ["", "## Failures", ""]
        for r in failures:
            lines.append(f"- **{r['id']}** ({r['category']})")
            for f in r["failures"]:
                lines.append(f"  - {f}")
    (report_dir / "eval_report.md").write_text("\n".join(lines) + "\n")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--conversations", type=Path, default=CONVERSATIONS)
    parser.add_argument("--threshold", type=float, default=1.0)
    parser.add_argument("--report-dir", type=Path, default=PROJECT_ROOT / "results")
    parser.add_argument("--live", action="store_true", help="use the real Anthropic API")
    args = parser.parse_args()

    settings = get_settings(live=args.live)
    kb = KnowledgeBase.from_docs_dir(settings.docs_dir, settings.chunk_max_chars)
    traces_path = args.report_dir / "eval_traces.jsonl"
    if traces_path.exists():
        traces_path.unlink()

    cases = [
        json.loads(line)
        for line in args.conversations.read_text().splitlines()
        if line.strip()
    ]

    results = []
    for case in cases:
        result = run_case(case, kb, settings, args.live, traces_path)
        marker = "PASS" if result["passed"] else "FAIL"
        print(f"[{marker}] {case['id']}")
        for failure in result["failures"]:
            print(f"       - {failure}")
        results.append(result)

    summary = write_reports(results, args.report_dir, args.threshold)
    print(
        f"\n{summary['passed']}/{summary['total']} passed "
        f"({summary['pass_rate']:.0%}); threshold {args.threshold:.0%}; "
        f"cost ${summary['total_cost_usd']:.4f}"
    )
    return 0 if summary["pass_rate"] >= args.threshold else 1


if __name__ == "__main__":
    raise SystemExit(main())
