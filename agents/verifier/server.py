import os
import sys

from dotenv import load_dotenv
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from mcp import StdioServerParameters

from shared.guardrails import build_agent_callbacks
from shared.model import get_model

load_dotenv()

MODEL_NAME = os.environ.get("MODEL_NAME", "gemini-3.5-flash-lite")

sandbox_tools = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=["mcp_servers/sandbox_mcp.py"],
            env=dict(os.environ),
        )
    )
)

verifier_agent = LlmAgent(
    model=get_model(),
    name="patch_verifier",
    instruction=(
        "1. Call run_tests_with_patch(test_command=...) once with no patch to confirm baseline failure. "
        "2. Call run_tests_with_patch(test_command=..., file_path=..., old_text=..., new_text=...) once to verify the fix. "
        "Return the return codes, applied_diff, and stdout/stderr, then call finish_task."
    ),
    tools=[sandbox_tools],
    mode="task",
    **build_agent_callbacks("patch_verifier"),
)

app = to_a2a(verifier_agent, host="127.0.0.1", port=8002)