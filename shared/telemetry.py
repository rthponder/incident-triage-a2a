import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TRACE_FILE = PROJECT_ROOT / "traces" / "triage_traces.jsonl"

INPUT_COST_PER_1M = float(os.environ.get("INPUT_COST_PER_1M", "0.10"))
OUTPUT_COST_PER_1M = float(os.environ.get("OUTPUT_COST_PER_1M", "0.40"))


def get_trace_file() -> Path:
    return Path(os.environ.get("TRACE_FILE", str(DEFAULT_TRACE_FILE)))


def estimate_cost_usd(input_tokens: int, output_tokens: int) -> float:
    return round(
        (input_tokens / 1_000_000) * INPUT_COST_PER_1M
        + (output_tokens / 1_000_000) * OUTPUT_COST_PER_1M,
        6,
    )


def log_trace_event(event: dict[str, Any]) -> None:
    trace_file = get_trace_file()
    trace_file.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": datetime.now(UTC).isoformat(),
        **event,
    }
    with trace_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")