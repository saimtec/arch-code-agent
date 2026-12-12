from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

from arch_code_agent.runtime.permissions import WorkspaceGuard

_IGNORED_DIRS = {"__pycache__", ".git", ".venv", ".pytest_cache"}


class ExecTools:

    def __init__(self, guard: WorkspaceGuard) -> None:
        self.guard = guard

    def verify_syntax(self, path: str = ".") -> str:
        target = self.guard.resolve_safe_path(path)
        if not target.exists():
            return f"Error: Path not found: {path}"

        py_files = (
            [target]
            if target.is_file() and target.suffix == ".py"
            else [
                p
                for p in sorted(target.rglob("*.py"))
                if not any(part in _IGNORED_DIRS for part in p.relative_to(self.guard.root_dir).parts)
            ]
        )

        if not py_files:
            return "No Python files found to check."

        errors: list[str] = []
        for py_file in py_files:
            try:
                source = py_file.read_text(encoding="utf-8")
                ast.parse(source, filename=self.guard.relpath(py_file))
            except SyntaxError as exc:
                errors.append(
                    f"{self.guard.relpath(py_file)}:{exc.lineno}:{exc.offset}: {exc.msg}"
                )

        if errors:
            return f"Syntax errors found ({len(errors)}):\n" + "\n".join(errors)
        return f"OK: checked {len(py_files)} Python files, 0 syntax errors."

    def run_tests(self, test_dir: str = "tests", timeout_sec: int = 30) -> str:
        target_test_dir = self.guard.resolve_safe_path(test_dir)
        if not target_test_dir.exists() or not target_test_dir.is_dir():
            return f"Error: Test directory not found: {test_dir}"

        rel_test_dir = self.guard.relpath(target_test_dir)
        env = os.environ.copy()

        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--run-tests", str(self.guard.root_dir), rel_test_dir]
        else:
            src_dir = str(Path(__file__).resolve().parents[2])
            existing_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pp}" if existing_pp else src_dir
            cmd = [
                sys.executable,
                "-m",
                "arch_code_agent.main",
                "--run-tests",
                str(self.guard.root_dir),
                rel_test_dir,
            ]

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self.guard.root_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=max(5, int(timeout_sec)),
            )
        except subprocess.TimeoutExpired:
            return f"FAIL: Test execution timed out after {timeout_sec}s."

        combined = "\n".join(
            part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
        ).strip()
        if len(combined) > 3000:
            combined = combined[:1400] + "\n... (output truncated) ...\n" + combined[-1400:]

        status = "PASS" if proc.returncode == 0 else "FAIL"
        return f"Test Result: {status} (exit code {proc.returncode})\n{combined}"

    def verify_ui(self, entrypoint: str = "main.py", timeout_sec: int = 20) -> str:
        target_ep = self.guard.resolve_safe_path(entrypoint)
        if not target_ep.is_file():
            return f"Error: Entrypoint not found: {entrypoint}"

        rel_ep = self.guard.relpath(target_ep)
        env = os.environ.copy()

        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--verify-ui", str(self.guard.root_dir), rel_ep]
        else:
            src_dir = str(Path(__file__).resolve().parents[2])
            existing_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pp}" if existing_pp else src_dir
            cmd = [
                sys.executable,
                "-m",
                "arch_code_agent.main",
                "--verify-ui",
                str(self.guard.root_dir),
                rel_ep,
            ]

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self.guard.root_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=max(5, int(timeout_sec)),
            )
        except subprocess.TimeoutExpired:
            return f"UI Verify: FAIL (timed out after {timeout_sec}s)"

        combined = "\n".join(
            part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
        ).strip()
        if len(combined) > 3000:
            combined = combined[:1400] + "\n... (output truncated) ...\n" + combined[-1400:]
        return combined or f"UI Verify: {'PASS' if proc.returncode == 0 else 'FAIL'} (exit code {proc.returncode})"
