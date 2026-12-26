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

repo_tools = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=["mcp_servers/repo_git_mcp.py"],
            env=dict(os.environ),
        )
    )
)

investigator_agent = LlmAgent(
    model=get_model(),
    name="code_log_investigator",
    instruction=(
        "Be concise and use at most 3–4 tool calls (read_file on the failing file/test and git_log). "
        "Do not guess without reading the files. Return: exact file_path, line number, commit hash, "
        "root cause, and the exact verbatim old_text and new_text strings to replace, then call finish_task."
    ),
    tools=[repo_tools],
    mode="task",
    **build_agent_callbacks("code_log_investigator"),
)

app = to_a2a(investigator_agent, host="127.0.0.1", port=8001)