# Multi-Agent Codebase and Incident Triage System

This project is an automated debugging assistant for software repositories. Given a failing test output or error message and a local Git repository, it finds the cause of the bug, writes a small fix, tests that fix safely in an isolated copy of the project, and returns a short report with timing and cost details.

## Why This Project Exists

When a single AI model is asked to read logs, search through source code, check Git history, edit files, and run tests all inside one conversation, several practical problems tend to appear:

- The conversation becomes very long, which makes the model slower, more expensive, and more likely to lose track of earlier details.
- Giving one model unrestricted access to run terminal commands and edit files directly creates a risk of accidental changes to the real repository.
- If a test keeps failing or a tool returns an error, the model can repeat the same action many times and spend API quota without stopping.
- Putting all logic inside one script makes it difficult to swap or test individual parts separately.

This project addresses those issues by splitting the work across three small, separate services that communicate over standard protocols and follow strict safety limits.

## How the System Works (In Plain English)

Instead of one large assistant doing everything, the work is divided into three focused roles. Each role runs as its own independent local web service:

1. **Triage Planner (Port 8000):** Receives the failing test output from the user. It does not touch any code or run any tests itself. Its job is to coordinate the other two services and assemble the final summary report.
2. **Code and Log Investigator (Port 8001):** Looks through the repository using read-only tools. It can list files, search code, read lines of a file, and inspect recent Git commits to find where the bug was introduced. It cannot edit files or run code.
3. **Patch Verifier (Port 8002):** Receives the proposed fix and test command. It copies the repository into a temporary folder, confirms that the test fails before the fix, applies the proposed change inside that temporary copy, and runs the test suite again to check whether the test passes. The original repository is never modified.

### Standards Used

- **Google ADK (Agent Development Kit):** A Python framework used to build the three agents, attach tools to them, and run deterministic safety checks before and after every model or tool call.
- **A2A (Agent-to-Agent Protocol):** An open standard that allows separate agent services to advertise what they can do (via a small JSON file at `/.well-known/agent-card.json`) and pass tasks to one another over HTTP.
- **MCP (Model Context Protocol):** An open standard for connecting AI agents to external tools. Here, two separate MCP servers enforce clear boundaries: `repo_git_mcp.py` provides read-only repository and Git access, whilst `sandbox_mcp.py` handles isolated test execution.

## Safety Limits and Observability

Every agent is wrapped with deterministic Python callbacks in `shared/guardrails.py` and `shared/telemetry.py`:

- **Step budget:** Each agent stops automatically if it exceeds a fixed number of model calls (`MAX_AGENT_STEPS`, default 12).
- **Token budget:** Each agent tracks input and output tokens and stops if it reaches `MAX_TOKEN_BUDGET` (default 40,000).
- **Loop detection:** If an agent calls the exact same tool with the exact same arguments more than twice in one run, the call is blocked and the agent is instructed to try another approach or stop.
- **Path and command restrictions:** The read-only server rejects any file path outside the target repository. The sandbox server only allows `pytest`, `python`, or `python3` commands and enforces a timeout on every test run.
- **Execution traces:** Every model call, tool call, latency figure, token count, estimated cost, and safety stop is written to a local JSONL trace file so performance can be inspected afterwards.

## Project Structure

```text
incident-triage-a2a/
├── agents/
│   ├── triage_planner/agent.py    # Coordinator agent (port 8000)
│   ├── investigator/server.py     # Read-only investigator A2A service (port 8001)
│   └── verifier/server.py         # Sandboxed verifier A2A service (port 8002)
├── mcp_servers/
│   ├── repo_git_mcp.py            # Read-only file and Git inspection tools
│   └── sandbox_mcp.py             # Temporary-directory patch and pytest runner
├── shared/
│   ├── model.py                   # Gemini model config with retry backoff
│   ├── guardrails.py              # Step, token, and loop-detection callbacks
│   ├── telemetry.py               # JSONL trace writer and cost estimator
│   └── summarize_traces.py        # CLI script to summarise trace metrics
├── benchmarks/
│   ├── setup_fixtures.py          # Generates 12 local Python bug repositories
│   ├── run_eval.py                # Automated end-to-end benchmark runner
│   └── results.json               # Recorded 12-bug evaluation output
├── .env.example                   # Template for local configuration
└── pyproject.toml                 # Python dependencies
```

## Getting Started

### Prerequisites

- Python 3.12
- `uv` (Python package manager)
- Git
- A Gemini API key from Google AI Studio

### 1. Install Dependencies

```bash
git clone [https://github.com/rthponder/incident-triage-a2a.git](https://github.com/rthponder/incident-triage-a2a.git)
cd incident-triage-a2a
uv sync
```

### 2. Configure Environment Variables

Copy the example file and add your Gemini API key along with the path to a local Git repository you want to inspect:

```bash
cp .env.example .env
```

Edit `.env` and set `GOOGLE_API_KEY` and `TARGET_REPO_PATH`.

### 3. Run the Three Services Locally

Open three separate terminals in the project root directory.

Terminal 1 (Investigator service on port 8001):

```bash
PYTHONPATH=. uv run uvicorn agents.investigator.server:app --host 127.0.0.1 --port 8001 --env-file .env
```

Terminal 2 (Verifier service on port 8002):

```bash
PYTHONPATH=. uv run uvicorn agents.verifier.server:app --host 127.0.0.1 --port 8002 --env-file .env
```

Terminal 3 (Triage Planner web interface on port 8000):

```bash
PYTHONPATH=. uv run adk web agents --port 8000
```

Open `http://127.0.0.1:8000` in your browser, select `triage_planner`, and paste a failing test output along with the test command (for example `pytest -q`).

### 4. View Trace Metrics

After running a triage request, summarise latency, A2A hops, tool calls, token usage, and guardrail triggers:

```bash
uv run python shared/summarize_traces.py
```

## Benchmark Evaluation

To test the system reproducibly without depending on external build environments, `benchmarks/setup_fixtures.py` creates 12 small Python repositories with two-commit Git histories covering common bug categories (off-by-one pagination, mutable default arguments, boundary conditions, LRU cache eviction, dictionary aliasing, exponential backoff, sliding-window rate limiting, CSV parsing, semantic version comparison, graph cycle detection, URL joining, and text slugification).

To generate the fixtures and run the evaluation suite (stop any manually running servers on ports 8001 and 8002 first):

```bash
uv run python benchmarks/setup_fixtures.py
PYTHONPATH=. uv run python benchmarks/run_eval.py --cooldown 45
```

### Recorded 12-Bug Benchmark Results (`gemini-3.5-flash-lite`)

| Metric | Result |
| :--- | :--- |
| Resolution Rate (verified passing patch + file citation) | 9 / 12 (75.0%) |
| Budget Termination (stopped within configured limits) | 12 / 12 (100.0%) |
| Tool Call Success Rate | 140 / 140 (100.0%) |
| Average Wall-Clock Latency per Issue | 34.1 s |
| Average A2A Hops per Issue | 2.0 |
| Total Estimated Token Cost (all 12 issues) | $0.034 (approx. $0.0029 per issue) |

On the 3 unresolved cases in this recorded run, the `patch_verifier` agent hit the 12-step guardrail after repeated text-matching mismatches, confirming that the step budget prevented runaway loops. Returning the current file contents on an exact-match error has since been added to `mcp_servers/sandbox_mcp.py` to improve recovery on those cases.

## Current Limitations and Non-Goals

- This project is a local research and engineering prototype for single-repository Python bugs.
- It does not automatically merge pull requests, modify live production systems, or perform multi-repository distributed tracing.
- Subprocess sandboxing isolates file edits in temporary directories with an allowlisted test command; an optional Docker mode (`SANDBOX_MODE=docker`) is included in `sandbox_mcp.py` for stricter container isolation when Docker is available.