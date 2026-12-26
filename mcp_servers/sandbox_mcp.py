import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("sandbox-verifier")
REPO_ROOT = Path(os.environ.get("TARGET_REPO_PATH", ".")).resolve()
TIMEOUT_SEC = int(os.environ.get("SANDBOX_TIMEOUT_SEC", "60"))
SANDBOX_MODE = os.environ.get("SANDBOX_MODE", "subprocess").lower()
SANDBOX_DOCKER_IMAGE = os.environ.get("SANDBOX_DOCKER_IMAGE", "triage-sandbox:py312")
ALLOWED_BINARIES = {"pytest", "python", "python3"}


def _apply_diff(work_dir: Path, unified_diff: str) -> tuple[bool, str, str]:
    patch_text = unified_diff.strip() + "\n"
    last_err = ""
    for strip_flag in ([], ["-p0"]):
        proc = subprocess.run(
            ["git", "apply", "--recount", "--whitespace=nowarn", *strip_flag, "-"],
            input=patch_text,
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0:
            mode = "p0" if strip_flag else "p1"
            return True, mode, ""
        last_err = proc.stderr
    return False, "failed", last_err


def _build_exec_cmd(work_dir: Path, cmd_parts: list[str]) -> tuple[list[str], str]:
    if SANDBOX_MODE == "docker" and shutil.which("docker"):
        docker_cmd = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--cpus",
            "1",
            "--memory",
            "512m",
            "--pids-limit",
            "128",
            "-v",
            f"{work_dir}:/workspace",
            "-w",
            "/workspace",
            SANDBOX_DOCKER_IMAGE,
            *cmd_parts,
        ]
        return docker_cmd, "docker"
    return cmd_parts, "subprocess"


@mcp.tool()
def run_tests_with_patch(
    test_command: str,
    unified_diff: str = "",
    file_path: str = "",
    old_text: str = "",
    new_text: str = "",
) -> dict:
    """Copy repo to an isolated temp workspace, apply either (file_path/old_text/new_text) or unified_diff, and run tests."""
    cmd_parts = shlex.split(test_command)
    if not cmd_parts or Path(cmd_parts[0]).name not in ALLOWED_BINARIES:
        return {
            "passed": False,
            "stage": "validation",
            "error": f"Blocked command '{test_command}'. Allowed binaries: {sorted(ALLOWED_BINARIES)}.",
        }

    with tempfile.TemporaryDirectory(prefix="triage_sandbox_") as tmp:
        work_dir = Path(tmp) / "repo"
        shutil.copytree(REPO_ROOT, work_dir, symlinks=True)

        patch_mode = "none"
        applied_diff = ""

        if file_path.strip() and old_text:
            target = (work_dir / file_path).resolve()
            if work_dir.resolve() not in target.parents or not target.is_file():
                return {"passed": False, "stage": "edit", "error": f"Invalid file_path: {file_path}"}
            src = target.read_text(encoding="utf-8")
            if old_text not in src:
                return {
                    "passed": False,
                    "stage": "edit",
                    "error": "old_text not found verbatim in file. Copy exact text from current_content.",
                    "current_content": src[:4000],
                }
            target.write_text(src.replace(old_text, new_text, 1), encoding="utf-8")
            patch_mode = "exact_replace"
            diff_proc = subprocess.run(
                ["git", "diff"], cwd=work_dir, capture_output=True, text=True, timeout=15, check=False
            )
            applied_diff = diff_proc.stdout[:4000]
        elif unified_diff.strip():
            ok, patch_mode, err = _apply_diff(work_dir, unified_diff)
            if not ok:
                return {"passed": False, "stage": "git_apply", "stderr": err[-4000:]}
            applied_diff = unified_diff[:4000]

        exec_cmd, active_mode = _build_exec_cmd(work_dir, cmd_parts)
        try:
            test_proc = subprocess.run(
                exec_cmd,
                cwd=None if active_mode == "docker" else work_dir,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SEC,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "passed": False,
                "stage": "timeout",
                "sandbox_mode": active_mode,
                "error": f"Test execution timed out after {TIMEOUT_SEC}s.",
            }

        return {
            "passed": test_proc.returncode == 0,
            "returncode": test_proc.returncode,
            "sandbox_mode": active_mode,
            "patch_apply_mode": patch_mode,
            "applied_diff": applied_diff,
            "stdout": test_proc.stdout[-4000:],
            "stderr": test_proc.stderr[-4000:],
        }


if __name__ == "__main__":
    mcp.run()