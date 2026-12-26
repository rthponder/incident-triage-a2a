import os
import re
import subprocess
from pathlib import Path

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("repo-git-readonly")
REPO_ROOT = Path(os.environ.get("TARGET_REPO_PATH", ".")).resolve()
SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/~^-]{1,64}$")
MAX_READ_LINES = 300
MAX_OUTPUT_CHARS = 8000


def _safe_path(rel_path: str) -> Path:
    target = (REPO_ROOT / rel_path).resolve()
    if REPO_ROOT not in target.parents and target != REPO_ROOT:
        raise ValueError("Access outside TARGET_REPO_PATH is blocked.")
    return target


def _safe_ref(ref: str) -> str:
    if not SAFE_REF_RE.match(ref) or ref.startswith("-"):
        raise ValueError(f"Invalid git ref: {ref}")
    return ref


def _run_git(args: list[str], max_chars: int = MAX_OUTPUT_CHARS) -> str:
    proc = subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    output = proc.stdout if proc.returncode == 0 else (proc.stderr or proc.stdout)
    if len(output) > max_chars:
        return output[:max_chars] + "\n... [truncated]"
    return output


@mcp.tool()
def list_files(subdir: str = "", limit: int = 200) -> list[str]:
    """List tracked files in the target repository (optionally under a subdirectory)."""
    args = ["ls-files"]
    if subdir.strip():
        safe = _safe_path(subdir)
        args.extend(["--", str(safe.relative_to(REPO_ROOT))])
    output = _run_git(args, max_chars=32000)
    files = [line for line in output.splitlines() if line.strip()]
    return files[: max(1, min(limit, 500))]


@mcp.tool()
def read_file(rel_path: str, start_line: int = 1, end_line: int = 200) -> str:
    """Read a line-numbered slice from a file inside the target repository."""
    path = _safe_path(rel_path)
    if not path.is_file():
        return f"Error: file not found: {rel_path}"
    start = max(1, start_line)
    end = min(end_line, start + MAX_READ_LINES - 1)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    sliced = lines[start - 1 : end]
    return "\n".join(f"{i}: {line}" for i, line in enumerate(sliced, start=start))


@mcp.tool()
def search_code(query: str, path_glob: str = "", max_matches: int = 40) -> str:
    """Search tracked files for a text pattern using git grep."""
    if not query.strip():
        return "Error: empty query."
    args = ["grep", "-n", "-I", "-F", "--", query]
    if path_glob.strip():
        args.append(path_glob.strip())
    output = _run_git(args, max_chars=MAX_OUTPUT_CHARS)
    lines = output.splitlines()
    if len(lines) > max_matches:
        return "\n".join(lines[:max_matches]) + f"\n... [{len(lines) - max_matches} more matches truncated]"
    return output or "No matches found."


@mcp.tool()
def git_log(limit: int = 15, rel_path: str = "") -> str:
    """Return recent git commits for the repository or a specific file."""
    n = max(1, min(limit, 50))
    args = ["log", f"-n{n}", "--oneline"]
    if rel_path.strip():
        safe = _safe_path(rel_path)
        args.extend(["--", str(safe.relative_to(REPO_ROOT))])
    return _run_git(args)


@mcp.tool()
def git_blame(rel_path: str, start_line: int = 1, end_line: int = 60) -> str:
    """Show line-by-line commit attribution for a line range in a file."""
    safe = _safe_path(rel_path)
    start = max(1, start_line)
    end = min(max(start, end_line), start + 100)
    return _run_git(["blame", "-L", f"{start},{end}", "--", str(safe.relative_to(REPO_ROOT))])


@mcp.tool()
def git_show(commit_hash: str) -> str:
    """Show commit metadata and diff for a specific commit hash."""
    ref = _safe_ref(commit_hash)
    return _run_git(["show", "--stat", "--patch", ref])


@mcp.tool()
def git_diff(base_ref: str = "HEAD~1", target_ref: str = "HEAD", rel_path: str = "") -> str:
    """Show diff between two git refs, optionally restricted to one file."""
    args = ["diff", _safe_ref(base_ref), _safe_ref(target_ref)]
    if rel_path.strip():
        safe = _safe_path(rel_path)
        args.extend(["--", str(safe.relative_to(REPO_ROOT))])
    return _run_git(args)


if __name__ == "__main__":
    mcp.run()