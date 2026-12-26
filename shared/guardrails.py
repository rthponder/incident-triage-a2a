import hashlib
import json
import os
import time
from typing import Any

from google.adk.models.llm_response import LlmResponse
from google.genai import types

from shared.telemetry import estimate_cost_usd, log_trace_event

MAX_AGENT_STEPS = int(os.environ.get("MAX_AGENT_STEPS", "12"))
MAX_TOKEN_BUDGET = int(os.environ.get("MAX_TOKEN_BUDGET", "40000"))
MAX_IDENTICAL_TOOL_CALLS = int(os.environ.get("MAX_IDENTICAL_TOOL_CALLS", "2"))
A2A_REMOTE_AGENTS = {"code_log_investigator", "patch_verifier"}


def _extract_sandbox_passed(tool_name: str, tool_response: Any) -> bool | None:
    if tool_name != "run_tests_with_patch":
        return None
    if isinstance(tool_response, dict):
        if "passed" in tool_response:
            return bool(tool_response["passed"])
        content = tool_response.get("content")
        if isinstance(content, list):
            for item in content:
                text = item.get("text") if isinstance(item, dict) else getattr(item, "text", None)
                if isinstance(text, str):
                    try:
                        parsed = json.loads(text)
                        if isinstance(parsed, dict) and "passed" in parsed:
                            return bool(parsed["passed"])
                    except Exception:
                        pass
    return None

def _short_circuit_response(message: str) -> LlmResponse:
    return LlmResponse(
        content=types.Content(
            role="model",
            parts=[types.Part(text=message)],
        )
    )


def build_agent_callbacks(agent_name: str) -> dict[str, Any]:
    state: dict[str, dict[str, Any]] = {}

    def _bucket(invocation_id: str) -> dict[str, Any]:
        if invocation_id not in state:
            state[invocation_id] = {
                "steps": 0,
                "tokens": 0,
                "tool_sigs": {},
                "model_t0": None,
                "tool_t0": {},
            }
        return state[invocation_id]

    def before_model_callback(callback_context: Any, llm_request: Any) -> LlmResponse | None:
        inv_id = getattr(callback_context, "invocation_id", "default")
        b = _bucket(inv_id)
        b["steps"] += 1
        b["model_t0"] = time.perf_counter()

        if b["steps"] > MAX_AGENT_STEPS:
            msg = f"[GUARDRAIL] Stopped {agent_name}: exceeded MAX_AGENT_STEPS={MAX_AGENT_STEPS}."
            log_trace_event(
                {
                    "agent": agent_name,
                    "invocation_id": inv_id,
                    "event_type": "guardrail_trip",
                    "reason": "step_budget",
                    "steps": b["steps"],
                }
            )
            return _short_circuit_response(msg)

        if b["tokens"] >= MAX_TOKEN_BUDGET:
            msg = f"[GUARDRAIL] Stopped {agent_name}: exceeded MAX_TOKEN_BUDGET={MAX_TOKEN_BUDGET}."
            log_trace_event(
                {
                    "agent": agent_name,
                    "invocation_id": inv_id,
                    "event_type": "guardrail_trip",
                    "reason": "token_budget",
                    "tokens": b["tokens"],
                }
            )
            return _short_circuit_response(msg)

        return None

    def after_model_callback(callback_context: Any, llm_response: Any) -> LlmResponse | None:
        inv_id = getattr(callback_context, "invocation_id", "default")
        b = _bucket(inv_id)
        latency_ms = (
            round((time.perf_counter() - b["model_t0"]) * 1000, 1)
            if b["model_t0"] is not None
            else 0.0
        )

        usage = getattr(llm_response, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        b["tokens"] += in_tok + out_tok

        log_trace_event(
            {
                "agent": agent_name,
                "invocation_id": inv_id,
                "event_type": "model_call",
                "step": b["steps"],
                "latency_ms": latency_ms,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cost_usd": estimate_cost_usd(in_tok, out_tok),
            }
        )
        return None

    def before_tool_callback(tool: Any, args: dict[str, Any], tool_context: Any) -> dict[str, Any] | None:
        inv_id = getattr(tool_context, "invocation_id", "default")
        b = _bucket(inv_id)
        tool_name = getattr(tool, "name", str(tool))
        sig_payload = json.dumps({"tool": tool_name, "args": args}, sort_keys=True, default=str)
        sig = hashlib.sha256(sig_payload.encode()).hexdigest()[:16]

        count = b["tool_sigs"].get(sig, 0) + 1
        b["tool_sigs"][sig] = count
        b["tool_t0"][tool_name] = time.perf_counter()

        if count > MAX_IDENTICAL_TOOL_CALLS:
            log_trace_event(
                {
                    "agent": agent_name,
                    "invocation_id": inv_id,
                    "event_type": "guardrail_trip",
                    "reason": "loop_detected",
                    "tool": tool_name,
                    "repeat_count": count,
                }
            )
            return {
                "error": (
                    f"Loop guardrail triggered: '{tool_name}' was called {count} times "
                    "with identical arguments. Use a different tool or finalize your answer."
                )
            }
        return None

    def after_tool_callback(
        tool: Any,
        args: dict[str, Any],
        tool_context: Any,
        tool_response: Any,
    ) -> dict[str, Any] | None:
        inv_id = getattr(tool_context, "invocation_id", "default")
        b = _bucket(inv_id)
        tool_name = getattr(tool, "name", str(tool))
        t0 = b["tool_t0"].pop(tool_name, None)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1) if t0 is not None else 0.0

        ok = True
        if isinstance(tool_response, dict) and ("error" in tool_response or tool_response.get("isError")):
            ok = False

        target_agent = args.get("agent_name") if isinstance(args, dict) else None
        is_a2a_hop = tool_name in A2A_REMOTE_AGENTS or target_agent in A2A_REMOTE_AGENTS

        log_trace_event(
            {
                "agent": agent_name,
                "invocation_id": inv_id,
                "event_type": "tool_call",
                "tool": tool_name,
                "target_agent": target_agent,
                "is_a2a_hop": is_a2a_hop,
                "latency_ms": latency_ms,
                "ok": ok,
                "sandbox_passed": _extract_sandbox_passed(tool_name, tool_response),
            }
        )
        return None

    return {
        "before_model_callback": before_model_callback,
        "after_model_callback": after_model_callback,
        "before_tool_callback": before_tool_callback,
        "after_tool_callback": after_tool_callback,
    }