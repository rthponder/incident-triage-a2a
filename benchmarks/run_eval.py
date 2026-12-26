import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx
from dotenv import load_dotenv
from google.adk.runners import InMemoryRunner
from google.genai import types

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = PROJECT_ROOT / "benchmarks" / "manifest.json"
TRACES_DIR = PROJECT_ROOT / "benchmarks" / "traces"
RESULTS_PATH = PROJECT_ROOT / "benchmarks" / "results.json"


async def _wait_for_card(url: str, timeout_sec: float = 20.0) -> None:
    deadline = time.perf_counter() + timeout_sec
    async with httpx.AsyncClient() as client:
        while time.perf_counter() < deadline:
            try:
                r = await client.get(url, timeout=2.0)
                if r.status_code == 200:
                    return
            except Exception:
                pass
            await asyncio.sleep(0.4)
    raise RuntimeError(f"Timed out waiting for A2A server at {url}")


def _parse_trace(trace_path: Path) -> dict:
    if not trace_path.exists():
        return {
            "latency_by_agent_ms": {},
            "a2a_hops": 0,
            "tool_ok": 0,
            "tool_total": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "cost_usd": 0.0,
            "guardrail_trips": 0,
            "sandbox_passed": False,
        }

    events = [
        json.loads(line)
        for line in trace_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    latency_by_agent: dict[str, float] = defaultdict(float)
    remote_invocations: set[str] = set()
    tokens_in = tokens_out = tool_total = tool_ok = guardrail_trips = 0
    total_cost = 0.0
    sandbox_passed = False

    for e in events:
        if e.get("agent") in {"code_log_investigator", "patch_verifier"} and e.get("invocation_id"):
            remote_invocations.add(e["invocation_id"])

        etype = e.get("event_type")
        if etype == "model_call":
            latency_by_agent[e["agent"]] += e.get("latency_ms", 0.0)
            tokens_in += e.get("input_tokens", 0)
            tokens_out += e.get("output_tokens", 0)
            total_cost += e.get("cost_usd", 0.0)
        elif etype == "tool_call":
            tool_total += 1
            if e.get("ok"):
                tool_ok += 1
            if e.get("tool") == "run_tests_with_patch" and e.get("sandbox_passed") is True:
                sandbox_passed = True
        elif etype == "guardrail_trip":
            guardrail_trips += 1

    return {
        "latency_by_agent_ms": {k: round(v, 1) for k, v in latency_by_agent.items()},
        "a2a_hops": len(remote_invocations),
        "tool_ok": tool_ok,
        "tool_total": tool_total,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": round(total_cost, 6),
        "guardrail_trips": guardrail_trips,
        "sandbox_passed": sandbox_passed,
    }


async def _run_case(case: dict, case_timeout_sec: int) -> dict:
    from agents.triage_planner.agent import root_agent

    TRACES_DIR.mkdir(parents=True, exist_ok=True)
    trace_path = TRACES_DIR / f"{case['id']}.jsonl"
    if trace_path.exists():
        trace_path.unlink()

    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    env["TARGET_REPO_PATH"] = case["repo_path"]
    env["TRACE_FILE"] = str(trace_path)
    os.environ["TRACE_FILE"] = str(trace_path)

    inv_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "agents.investigator.server:app", "--host", "127.0.0.1", "--port", "8001"],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ver_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "agents.verifier.server:app", "--host", "127.0.0.1", "--port", "8002"],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    t0 = time.perf_counter()
    final_text = ""
    timed_out = False
    error = None

    try:
        await _wait_for_card("http://127.0.0.1:8001/.well-known/agent-card.json")
        await _wait_for_card("http://127.0.0.1:8002/.well-known/agent-card.json")

        runner = InMemoryRunner(agent=root_agent)
        session = await runner.session_service.create_session(
            app_name=runner.app_name,
            user_id="eval",
            session_id=case["id"],
        )
        msg = types.Content(role="user", parts=[types.Part(text=case["issue_prompt"])])

        async def _collect() -> str:
            chunks = []
            async for event in runner.run_async(
                user_id="eval",
                session_id=session.id,
                new_message=msg,
            ):
                if getattr(event, "content", None) and getattr(event, "content", None).parts:
                    for part in event.content.parts:
                        if getattr(part, "text", None):
                            chunks.append(part.text)
            return "\n".join(chunks)

        final_text = await asyncio.wait_for(_collect(), timeout=case_timeout_sec)
    except TimeoutError:
        timed_out = True
    except Exception as exc:
        error = str(exc)
    finally:
        for p in (inv_proc, ver_proc):
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()

    wall_ms = round((time.perf_counter() - t0) * 1000, 1)
    trace = _parse_trace(trace_path)
    cited_expected = case["expected_file"] in final_text
    resolved = bool(trace["sandbox_passed"] and cited_expected)

    return {
        "id": case["id"],
        "category": case["category"],
        "resolved": resolved,
        "sandbox_passed": trace["sandbox_passed"],
        "cited_expected_file": cited_expected,
        "timed_out": timed_out,
        "error": error,
        "wall_ms": wall_ms,
        **trace,
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--cooldown", type=int, default=35)
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if args.limit > 0:
        manifest = manifest[: args.limit]

    results = []
    for idx, case in enumerate(manifest, start=1):
        print(f"[{idx}/{len(manifest)}] Running {case['id']} ...", flush=True)
        res = await _run_case(case, args.timeout)
        results.append(res)
        status = "RESOLVED" if res["resolved"] else "FAILED"
        print(
            f"  -> {status} | wall={res['wall_ms']}ms | hops={res['a2a_hops']} "
            f"| tools={res['tool_ok']}/{res['tool_total']} | cost=${res['cost_usd']:.6f} "
            f"| trips={res['guardrail_trips']}",
            flush=True,
        )
        if idx < len(manifest) and args.cooldown > 0:
            print(f"  Cooling down {args.cooldown}s for API RPM limit...", flush=True)
            await asyncio.sleep(args.cooldown)

    total = len(results)
    resolved_cnt = sum(1 for r in results if r["resolved"])
    within_budget = sum(1 for r in results if not r["timed_out"])
    tool_ok = sum(r["tool_ok"] for r in results)
    tool_total = sum(r["tool_total"] for r in results)
    total_cost = sum(r["cost_usd"] for r in results)
    avg_wall = round(sum(r["wall_ms"] for r in results) / max(1, total), 1)
    avg_hops = round(sum(r["a2a_hops"] for r in results) / max(1, total), 2)

    summary = {
        "cases_run": total,
        "resolution_rate_pct": round((resolved_cnt / max(1, total)) * 100, 1),
        "guardrail_termination_pct": round((within_budget / max(1, total)) * 100, 1),
        "tool_success_rate_pct": round((tool_ok / max(1, tool_total)) * 100, 1),
        "avg_wall_ms": avg_wall,
        "avg_a2a_hops": avg_hops,
        "total_cost_usd": round(total_cost, 6),
        "results": results,
    }
    RESULTS_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n=== Benchmark Summary ===")
    print(f"Resolution Rate:       {resolved_cnt}/{total} ({summary['resolution_rate_pct']}%)")
    print(f"Budget Termination:    {within_budget}/{total} ({summary['guardrail_termination_pct']}%)")
    print(f"Tool Success Rate:     {tool_ok}/{tool_total} ({summary['tool_success_rate_pct']}%)")
    print(f"Avg Wall Latency:      {avg_wall} ms")
    print(f"Avg A2A Hops / Issue:  {avg_hops}")
    print(f"Total Est. Token Cost: ${summary['total_cost_usd']:.6f}")
    print(f"Saved full report to {RESULTS_PATH}")


if __name__ == "__main__":
    asyncio.run(main())