import os

from dotenv import load_dotenv
from google.adk.agents import LlmAgent
from google.adk.agents.remote_a2a_agent import (
    AGENT_CARD_WELL_KNOWN_PATH,
    RemoteA2aAgent,
)

from shared.guardrails import build_agent_callbacks
from shared.model import get_model

load_dotenv()

MODEL_NAME = os.environ.get("MODEL_NAME", "gemini-3.5-flash-lite")

investigator_proxy = RemoteA2aAgent(
    name="code_log_investigator",
    description="Searches codebase and git history to identify root causes and propose a unified diff.",
    agent_card=f"http://127.0.0.1:8001{AGENT_CARD_WELL_KNOWN_PATH}",
    mode="task",
)

verifier_proxy = RemoteA2aAgent(
    name="patch_verifier",
    description="Reproduces failures and verifies proposed unified diffs in an isolated sandbox.",
    agent_card=f"http://127.0.0.1:8002{AGENT_CARD_WELL_KNOWN_PATH}",
    mode="task",
)

root_agent = LlmAgent(
    model=get_model(),
    name="triage_planner",
    instruction=(
        "1. Delegate to code_log_investigator to get file_path, line number, commit hash, root cause, and exact old_text/new_text. "
        "2. Delegate to patch_verifier with the test_command and exact file_path, old_text, and new_text. "
        "3. Return a concise triage report with: Root Cause (file, line, commit hash), Applied Diff, and Sandbox Test Results."
    ),
    sub_agents=[investigator_proxy, verifier_proxy],
    **build_agent_callbacks("triage_planner"),
)