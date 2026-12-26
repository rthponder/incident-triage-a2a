import json
import os
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRACE_FILE = Path(os.environ.get("TRACE_FILE", PROJECT_ROOT / "traces" / "triage_traces.jsonl"))

if not TRACE_FILE.exists():
    print("No trace file found yet.")
    raise SystemExit(0)

events = [
    json.loads(line)
    for line in TRACE_FILE.read_text(encoding="utf-8").splitlines()
    if line.strip()
]

latency_by_agent: dict[str, float] = defaultdict(float)
tokens_in = tokens_out = a2a_hops = tool_total = tool_ok = guardrail_trips = 0
total_cost = 0.0

for e in events:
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
        if e.get("is_a2a_hop"):
            a2a_hops += 1
    elif etype == "guardrail_trip":
        guardrail_trips += 1

print("Per-agent model latency (ms):", {k: round(v, 1) for k, v in latency_by_agent.items()})
print(f"A2A hops: {a2a_hops}")
print(f"Tool calls: {tool_ok}/{tool_total} succeeded")
print(f"Tokens: {tokens_in} in / {tokens_out} out (est. ${total_cost:.6f})")
print(f"Guardrail trips: {guardrail_trips}")